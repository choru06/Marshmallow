"""Refreshing unchanged articles must not mutate existing reading state."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native.reader_core import ReaderStore

URL = 'https://example.org/feed'


def article(i, changed=False):
    return dict(key=str(i), title=f'Title {i}' + (' updated' if changed else ''),
                link=f'https://example.org/{i}', body='한글 Blender render scene ' * 170 + str(i),
                published='2026-12-01')


class MergeCostTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ReaderStore(Path(tmp.name) / 'private' / 'feeds.sqlite3')
        self.addCleanup(self.store.close)

    def snapshot(self):
        return [list(map(tuple, self.store.db.execute('SELECT * FROM ' + table + ' ORDER BY id')))
                for table in ('feeds', 'articles')]

    def test_unchanged_refresh_does_not_update_rows(self):
        rows = [article(i) for i in range(200)]
        feed = self.store.merge(URL, 'Title', rows)
        aid = self.store.articles(feed)[0]['id']
        self.store.flag(aid, 'unread', False)
        self.store.flag(aid, 'starred', True)
        before = self.snapshot()
        count = self.store.db.total_changes
        self.assertEqual(self.store.merge(URL, 'Title', iter(rows), existing=True), feed)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.store.db.total_changes-count, 0)

    def test_each_field_change_is_applied_and_reading_identity_preserved(self):
        row = article(1)
        feed = self.store.merge(URL, 'Title', [row])
        aid = self.store.articles(feed)[0]['id']
        self.store.flag(aid, 'unread', False)
        self.store.flag(aid, 'starred', True)
        old = dict(self.store.detail(aid))
        for field, value in [('title', '다른 제목'), ('link', 'https://example.org/new'),
                             ('body', 'Changed body'), ('published', '2026-12-02')]:
            row[field] = value
            changes = self.store.db.total_changes
            self.store.merge(URL, 'Title', [row], existing=True)
            self.assertEqual(self.store.db.total_changes-changes, 1)
            current = dict(self.store.detail(aid))
            self.assertEqual(current[field], value)
            for k in ('id','feed','seen','unread','starred'):
                self.assertEqual(current[k], old[k])
        changes = self.store.db.total_changes
        self.store.merge(URL, 'Renamed feed', [row], existing=True)
        self.assertEqual(self.store.db.total_changes-changes, 1)
        self.assertEqual(self.store.feeds()[0]['title'], 'Renamed feed')

    def test_ordered_duplicate_retention_and_failed_generator_rollback(self):
        row = article(1)
        with patch('apps.native.reader_core.time.time_ns',return_value=1000):
            feed = self.store.merge(URL, 'Title', [row, dict(row,title='last'), article(2)])
        rows = self.store.articles(feed)
        self.assertEqual([r['title'] for r in rows], ['last','Title 2'])
        first = dict(self.store.detail(rows[0]['id']))
        self.assertEqual(first['seen'],1000)
        self.store.flag(first['id'],'starred',True)
        before = self.snapshot()
        def invalid():
            yield article(3)
            yield {'key':'broken'}
        with self.assertRaises(KeyError):
            self.store.merge(URL,'Rollback',invalid(),existing=True)
        self.assertEqual(self.snapshot(),before)
        with patch('apps.native.reader_core.MAX_ARTICLES',2):
            self.store.merge(URL,'Title',[article(4)],existing=True)
        self.assertEqual({r['title'] for r in self.store.articles(feed)}, {'last','Title 4'})
        self.store.remove(feed)
        with self.assertRaisesRegex(ValueError,'feed-removed'):
            self.store.merge(URL,'Title',[article(5)],existing=True)
        self.assertEqual(self.store.articles(),[])

    def test_clock_rollback_does_not_evict_new_articles(self):
        with patch('apps.native.reader_core.time.time_ns', return_value=10000):
            feed = self.store.merge(URL, 'Feed', [article(i) for i in range(500)])
        first = self.store.articles(feed)[0]['id']
        self.store.flag(first, 'starred', True)
        self.store.flag(first, 'unread', False)
        old = self.store.detail(first)
        with patch('apps.native.reader_core.time.time_ns', return_value=10):
            self.store.merge(URL, 'Feed', iter([article(500), article(501), article(0)]), existing=True)
        rows = self.store.articles(feed)
        self.assertEqual(len(rows), 500)
        self.assertEqual([r['title'] for r in rows[:3]], ['Title 500', 'Title 501', 'Title 0'])
        self.assertEqual(self.store.detail(first), old)
        self.assertNotIn('Title 499', {r['title'] for r in rows})

    def test_equal_clock_and_multiple_connections_keep_global_order(self):
        other = ReaderStore(Path(self.store.db.execute('PRAGMA database_list').fetchone()[2]))
        self.addCleanup(other.close)
        with patch('apps.native.reader_core.time.time_ns', return_value=1000):
            self.store.merge(URL, 'Feed', [article(0), article(1)])
            other.merge('https://example.org/other', 'Other', [article(2), article(3)])
            self.store.merge(URL, 'Feed', [article(4), article(5)], existing=True)
        rows = self.store.articles()
        self.assertEqual([r['title'] for r in rows], [f'Title {i}' for i in (4, 5, 2, 3, 0, 1)])
        self.assertEqual(len({self.store.detail(r['id'])['seen'] for r in rows}), 6)
        self.assertEqual([r['id'] for r in self.store.articles(oldest=True)], [r['id'] for r in rows[::-1]])

    def test_bounded_generator_rollback(self):
        feed = self.store.merge(URL, 'Feed', [article(0)])
        before = self.snapshot()
        consumed = []
        def rows():
            for i in range(1000):
                consumed.append(i)
                yield article(i)
        with self.assertRaisesRegex(ValueError, 'article-limit'):
            self.store.merge(URL, 'Rename', rows(), existing=True)
        self.assertEqual(len(consumed), 501)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.store.db.in_transaction)

    def test_arrival_order_overflow_rolls_back(self):
        self.store.merge(URL, 'Feed', [article(0)])
        self.store.db.execute('UPDATE articles SET seen=?', (2**63-1,))
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, 'article-order-limit'):
            self.store.merge(URL, 'Changed', [article(1)], existing=True)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.store.db.in_transaction)
