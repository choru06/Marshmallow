"""Reader input equivalence and set-based read acknowledgement contracts."""
import random
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import xml.etree.ElementTree as ET

from apps.native import reader_core as core


def original_plain(value, limit):
    parser = core.Plain()
    parser.feed(value)
    parser.close()
    return '\n'.join(' '.join(line.split()) for line in ''.join(parser.parts).splitlines() if line.strip())[:limit]


def article_rows(count):
    return [dict(key=f'{i:064x}', title=f'기사 {i}', link='', body='본문', published='')
            for i in range(count)]


class ReaderIngestBatchTests(unittest.TestCase):
    def test_plain_equivalence_and_markup_boundary(self):
        cases = ['', '  ', '  한글  ABC  ', 'A\r\nB\u2028C\x85D', 'a\v\f\x1c\x1d\x1eb',
                 '&amp; &lt;script&gt; &unknown; &#x1F600;', '<p>first</p><script>hidden</script>last',
                 '<!-- secret --> <p a="x>y">visible</p>', 'literal < 10', '<b incomplete',
                 '<style>hide</style>good', 'one\r\n\r\n  two  ', '\u00a0\u3000 A B', 'x' * 9000]
        rng = random.Random(105)
        alphabet = 'a한A\n\r\t\v\f\x1c\x85\u2028\u2029&< >;#'
        cases.extend(''.join(rng.choices(alphabet, k=rng.randrange(100))) for _ in range(1000))
        for value in cases:
            for limit in (0, 1, 9, 128, 8192):
                self.assertEqual(core.plain(value, limit), original_plain(value, limit))
        with patch.object(core, 'Plain', side_effect=AssertionError('unneeded parser')):
            self.assertEqual(core.plain('  한글  plain\n  text ', 8192), '한글 plain\ntext')
        self.assertEqual(core.plain('<script>hidden</script>&amp;', 100), '&')

    def test_url_character_gate_and_full_validation(self):
        for code in (*range(256), 0x2028, 0xd800, 0x10ffff):
            char = chr(code)
            self.assertEqual(bool(core.UNSAFE_URL.search(char)), code <= 32 or code >= 127 or char == '\\')
        valid = 'https://example.test/path?q=hello%20world'
        self.assertEqual(core.https_url(valid), valid)
        for url in ('https://example.test/a\\b', 'https://example.test/한글', 'https://example.test/\n',
                    'http://example.test', 'https://user@example.test', 'https://example.test:80',
                    'https://example.test/#fragment', 'https://example.test./'):
            with self.assertRaises(ValueError):
                core.https_url(url)

    def test_leaf_and_nested_xml_duplicate_and_limits(self):
        node = ET.fromstring('<a><leaf>hello</leaf><nested>one<b>two</b>three</nested><empty/></a>')
        for tag in ('leaf', 'nested', 'empty', 'missing'):
            child = node.find(tag)
            self.assertEqual(core.content(node, tag), ''.join(child.itertext()) if child is not None else '')
        xml = b'<rss><channel><title>News</title><item><guid>same</guid><title>first</title><description>plain</description></item><item><guid>same</guid><title>duplicate</title><description><![CDATA[<script>secret</script>]]></description></item></channel></rss>'
        with patch.object(core, 'content', wraps=core.content) as read:
            title, items, limited = core.parse_feed(xml, 'https://example.test/feed')
        self.assertEqual((title, [i['body'] for i in items], limited), ('News', ['plain'], False))
        self.assertEqual(sum(call.args[1] == 'description' for call in read.call_args_list), 1)
        for xml in (b'<!DOCTYPE rss><rss/>', b'<!ENTITY x "a"><rss/>', b'<rss>\0</rss>'):
            with self.assertRaises(ValueError):
                core.parse_feed(xml, 'https://example.test/feed')

    def test_atom_base_and_legacy_id_survive_duplicate_body_skip(self):
        import hashlib
        xml = b'''<feed xmlns="http://www.w3.org/2005/Atom" xml:base="https://cdn.example.test/root/">
          <title type="text">Literal &lt;title&gt;</title>
          <entry xml:base="child/"><title type="text">A &lt;b&gt;</title><link href="article"/>
            <content type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml">visible<script>hidden</script></div></content>
          </entry>
          <entry xml:base="other/"><title>duplicate</title><link href="article"/>
            <content type="html">&lt;p&gt;duplicate&lt;/p&gt;</content>
          </entry>
        </feed>'''
        title, items, limited = core.parse_feed(xml, 'https://example.test/feed')
        self.assertEqual(title, 'Literal <title>')
        self.assertFalse(limited)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['key'], hashlib.sha256(b'https://example.test/article').hexdigest())
        self.assertEqual(items[0]['link'], 'https://cdn.example.test/root/child/article')
        self.assertEqual(items[0]['title'], 'A <b>')
        self.assertEqual(items[0]['body'], 'visible')

    def test_batch_preserves_unread_flags_and_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = core.ReaderStore(Path(tmp) / 'private/store.sqlite3')
            self.addCleanup(store.close)
            first = store.merge('https://example.test/a', 'A', article_rows(500))
            second = store.merge('https://example.test/b', 'B', article_rows(3))
            ids = [r['id'] for r in store.articles(first)]
            other = [r['id'] for r in store.articles(second)]
            store.flag(ids[0], 'unread', False)
            store.flag(ids[1], 'starred', True)
            with self.assertRaises(ValueError):
                store.mark_read_batch([ids[1], 'g' * 64])
            self.assertEqual(store.detail(ids[1])['unread'], 1)
            for invalid in ([], [True], ['a' * 63], ['A' * 64], ['a' * 64 + '\n'], [ids[0]] * 501):
                with self.assertRaises(ValueError):
                    store.mark_read_batch(invalid)
            statements = []
            store.db.set_trace_callback(statements.append)
            self.assertEqual(store.mark_read_batch(ids[:498] + [ids[1], 'f' * 64]), 497)
            store.db.set_trace_callback(None)
            self.assertEqual(sum(s.startswith('UPDATE articles') for s in statements), 1)
            self.assertEqual(store.detail(ids[1])['starred'], 1)
            self.assertEqual(store.detail(ids[-1])['unread'], 1)
            self.assertTrue(all(store.detail(a)['unread'] for a in other))
            self.assertEqual(store.mark_read_batch(ids), 2)
            self.assertEqual(store.mark_read_batch(ids), 0)

    def test_lower_sqlite_limit_keeps_one_transaction(self):
        if not hasattr(sqlite3.Connection, 'setlimit'):
            self.skipTest('connection limit API unavailable')
        with tempfile.TemporaryDirectory() as tmp:
            store = core.ReaderStore(Path(tmp) / 'private/store.sqlite3')
            self.addCleanup(store.close)
            feed = store.merge('https://example.test/a', 'A', article_rows(15))
            ids = [r['id'] for r in store.articles(feed)]
            store.db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 5)
            # Inject failure in a later UPDATE; the first batch must roll back.
            calls = 0
            def auth(action, table, column, database, source):
                nonlocal calls
                if action == sqlite3.SQLITE_UPDATE and table == 'articles':
                    calls += 1
                    if calls >= 2:
                        return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            # Different SQL shapes cause separate authorizer calls.
            store.db.set_authorizer(auth)
            with self.assertRaises(sqlite3.DatabaseError):
                store.mark_read_batch(ids[:8])
            store.db.set_authorizer(None)
            self.assertTrue(all(store.detail(a)['unread'] for a in ids))
            self.assertEqual(store.mark_read_batch(ids), 15)


if __name__ == '__main__':
    unittest.main()
