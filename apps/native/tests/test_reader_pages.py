from pathlib import Path
import tempfile
import unittest
from apps.native.reader_core import ReaderStore, PAGE_SIZE


class ReaderPageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'private/reader.sqlite3'
        self.store = ReaderStore(self.path)
        self.addCleanup(self.store.close)

    def fill(self, feeds=3, count=200):
        return [self.store.merge(f'https://example.org/{f}', f'Feed {f}', [
            dict(key=str(i), title=f'Article {i}', link='', body='한글' if i % 2 else 'plain', published='')
            for i in range(count)]) for f in range(feeds)]

    def test_all_articles_beyond_old_limit_and_stable_sort(self):
        self.fill()
        self.store.db.execute('UPDATE articles SET seen=1 WHERE rowid % 3=0')
        for oldest in (False, True):
            expected = [row[0] for row in self.store.db.execute(
                'SELECT id FROM articles ORDER BY seen ' + ('ASC' if oldest else 'DESC') + ',id')]
            ids = []
            for offset in range(0, 600, PAGE_SIZE):
                page = self.store.article_page(oldest=oldest, offset=offset)
                self.assertEqual((page['total'], page['offset'], page['pageSize']), (600, offset, PAGE_SIZE))
                self.assertEqual(len(page['rows']), PAGE_SIZE)
                ids.extend(row['id'] for row in page['rows'])
            self.assertEqual(ids, expected)
            self.assertEqual(len(set(ids)), 600)

    def test_filter_and_batch_read_clamp_page(self):
        feed = self.fill(feeds=1, count=200)[0]
        page = self.store.article_page(feed, mode='unread', offset=100)
        self.assertEqual(page['total'], 200)
        self.store.mark_read_batch([row['id'] for row in page['rows']])
        page = self.store.article_page(feed, mode='unread', offset=100)
        self.assertEqual((page['total'], page['offset'], len(page['rows'])), (100, 0, 100))
        self.assertEqual(self.store.article_page(feed, query='한글', body_search=True)['total'], 100)
        self.assertEqual(self.store.article_page(feed, query='한글')['total'], 0)
        self.assertEqual(self.store.article_page(feed, mode='starred', offset=100),
                         dict(rows=[], total=0, offset=0, pageSize=100))

    def test_matching_unread_snapshot_honors_filters_and_caps_at_500(self):
        first, _, _ = self.fill(feeds=3, count=400)
        for oldest, order in ((False, 'DESC'), (True, 'ASC')):
            expected = [row[0] for row in self.store.db.execute(
                f'SELECT id FROM articles WHERE body=? ORDER BY seen {order},id', ('한글',))]
            self.assertEqual(len(expected), 600)
            ids, limited = self.store.matching_unread_ids(query='한글', body_search=True, oldest=oldest)
            self.assertTrue(limited)
            self.assertEqual(ids, expected[:500])

        matching_feed = self.store.article_page(first, query='한글', body_search=True)['rows']
        keep, already_read = (row['id'] for row in matching_feed[:2])
        self.store.flag(keep, 'starred', True)
        self.store.flag(already_read, 'starred', True)
        self.store.flag(already_read, 'unread', False)
        self.assertEqual(self.store.matching_unread_ids(first, mode='starred', query='한글', body_search=True),
                         ([keep], False))
        for feed, mode, search in ((first, 'all', '한글'), (first, 'starred', 'plain')):
            self.assertEqual(self.store.matching_unread_ids(feed, mode=mode, query=search), ([], False))

        ids, limited = self.store.matching_unread_ids(mode='unread', query='한글', body_search=True)
        self.assertTrue(limited)
        self.assertEqual(self.store.mark_read_batch(ids), 500)
        self.assertEqual(self.store.article_page(mode='unread', query='한글', body_search=True)['total'], 99)
        self.assertTrue(self.store.detail(already_read)['starred'])

    def test_count_and_page_same_read_snapshot(self):
        self.store.db.execute('PRAGMA journal_mode=WAL')
        feed = self.fill(feeds=1, count=1)[0]
        other = ReaderStore(self.path)
        self.addCleanup(other.close)
        changed = []
        def update(sql):
            if 'ORDER BY seen' in sql and 'OFFSET' in sql and not changed:
                changed.append(True)
                other.merge('https://example.org/0', 'Feed 0', [dict(key='new', title='new', link='', body='', published='')])
        self.store.db.set_trace_callback(update)
        try:
            page = self.store.article_page(feed)
        finally:
            self.store.db.set_trace_callback(None)
        self.assertEqual(changed, [True])
        self.assertEqual((page['total'], len(page['rows'])), (1, 1))
        self.assertEqual(self.store.article_page(feed)['total'], 2)
        self.assertFalse(self.store.db.in_transaction)

    def test_invalid_offsets_and_filters_leave_no_transaction(self):
        for offset in (-1, 1, True, 16001):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                self.store.article_page(offset=offset)
        with self.assertRaises(ValueError):
            self.store.article_page(mode='invalid')
        self.assertFalse(self.store.db.in_transaction)

    def test_multiterm_search_normalizes_each_field_once_and_preserves_scope(self):
        from unittest.mock import patch
        from apps.native import reader_core
        title, body = 'Blender café', '한글 asset Straße'
        feed = self.store.merge('https://example.org/search', 'Search', [
            dict(key='1', title=title, link='', body=body, published='')])
        query = 'cafe\u0301 한글 asset STRASSE'
        # Register SQLite callbacks while the normalization function is patched.
        with patch.object(reader_core, 'search_key', wraps=reader_core.search_key) as normalize:
            other = ReaderStore(self.path)
            self.addCleanup(other.close)
            got = other.articles(feed, query=query, body_search=True)
            self.assertEqual(len(got), 1)
            self.assertEqual(sum(call.args == (title,) for call in normalize.call_args_list), 1)
            self.assertEqual(sum(call.args == (body,) for call in normalize.call_args_list), 1)
            aid = got[0]['id']
            self.assertEqual(other.articles(feed, query=query), [])
            self.assertEqual(other.article_page(feed, query=query, body_search=True)['rows'], got)
            self.assertEqual(other.matching_unread_ids(feed, query=query, body_search=True), ([aid], False))
            self.assertEqual(other.articles(feed, query='asset missing', body_search=True), [])
            other.flag(aid, 'unread', False)
            self.assertEqual(other.matching_unread_ids(feed, query=query, body_search=True), ([], False))

    def test_batch_read_single_update_preserves_flags_and_exact_count(self):
        self.fill(feeds=2, count=300)
        ids = [row[0] for row in self.store.db.execute('SELECT id FROM articles ORDER BY id')]
        selected = ids[:498]
        self.store.flag(selected[0], 'unread', False)
        self.store.flag(selected[1], 'starred', True)
        trace = []
        self.store.db.set_trace_callback(trace.append)
        try:
            self.assertEqual(self.store.mark_read_batch(selected + [selected[1], 'f' * 64]), 497)
            self.assertEqual(sum(sql.startswith('UPDATE articles') for sql in trace), 1)
            trace.clear()
            with self.assertRaises(ValueError):
                self.store.mark_read_batch([ids[-1], 'invalid'])
            self.assertEqual(trace, [])
        finally:
            self.store.db.set_trace_callback(None)
        self.assertTrue(self.store.detail(selected[1])['starred'])
        self.assertTrue(self.store.detail(ids[-1])['unread'])
        self.assertEqual(self.store.mark_read_batch(selected), 0)

    def test_batch_read_write_failure_rolls_back(self):
        self.fill(feeds=1, count=10)
        ids = [row[0] for row in self.store.db.execute('SELECT id FROM articles ORDER BY id')]
        self.store.db.execute(
            "CREATE TRIGGER abort_read BEFORE UPDATE ON articles WHEN old.id='" + ids[5] +
            "' BEGIN SELECT RAISE(ABORT,'fixture'); END")
        import sqlite3
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.mark_read_batch(ids)
        self.assertEqual(self.store.article_page(mode='unread')['total'], 10)
        self.assertFalse(self.store.db.in_transaction)

    def test_body_page_matches_once_and_clamps_with_stable_order(self):
        from unittest.mock import Mock
        from apps.native import reader_core
        self.fill(feeds=2, count=200)
        self.store.db.execute('UPDATE articles SET seen=1 WHERE rowid % 3=0')
        match = Mock(wraps=reader_core.matches_terms)
        self.store.db.create_function('matches_terms', 3, match, deterministic=True)
        for oldest in (False, True):
            order = 'ASC' if oldest else 'DESC'
            expected = [dict(row) for row in self.store.db.execute(
                'SELECT id,feed,title,published,unread,starred FROM articles '
                'WHERE body=? ORDER BY seen ' + order + ',id', ('한글',))]
            match.reset_mock()
            page = self.store.article_page(query='Article 한글', body_search=True,
                                           oldest=oldest, offset=16000)
            self.assertEqual(page, dict(rows=expected[100:], total=200, offset=100, pageSize=100))
            self.assertEqual(match.call_count, 400)
        match.reset_mock()
        self.assertEqual(self.store.article_page(query='Article absent', body_search=True),
                         dict(rows=[], total=0, offset=0, pageSize=100))
        self.assertEqual(match.call_count, 400)
        self.assertFalse(self.store.db.in_transaction)

    def test_empty_title_page_matches_once(self):
        from unittest.mock import Mock
        from apps.native import reader_core
        self.fill(feeds=2, count=200)
        match = Mock(wraps=reader_core.matches_terms)
        self.store.db.create_function('matches_terms', 3, match, deterministic=True)
        for oldest in (False, True):
            match.reset_mock()
            self.assertEqual(self.store.article_page(query='Article absent', oldest=oldest, offset=16000),
                             dict(rows=[], total=0, offset=0, pageSize=PAGE_SIZE))
            self.assertEqual(match.call_count, 400)
            self.assertFalse(self.store.db.in_transaction)

    def test_empty_feed_omits_payload_query(self):
        self.fill(feeds=2, count=200)
        trace = []
        self.store.db.set_trace_callback(trace.append)
        try:
            self.assertEqual(self.store.article_page(feed='missing', offset=16000),
                             dict(rows=[], total=0, offset=0, pageSize=PAGE_SIZE))
        finally:
            self.store.db.set_trace_callback(None)
        self.assertEqual(sum(sql.startswith('SELECT count(*) FROM articles') for sql in trace), 1)
        self.assertFalse(any('ORDER BY seen' in sql for sql in trace), trace)
        self.assertFalse(self.store.db.in_transaction)
