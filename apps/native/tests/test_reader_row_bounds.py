"""Bound oversized on-disk feed and article records before Python decoding."""
from pathlib import Path
import sqlite3
import tempfile
import unittest

from apps.native.reader_core import ReaderStore, MAX_BODY, MAX_READER_ROW_BYTES


class ReaderRowBoundTests(unittest.TestCase):
    def test_limit_preserves_normal_rows_and_rejects_oversized_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'private/reader.db'
            store = ReaderStore(path)
            try:
                feed, aid = 'f' * 64, 'a' * 64
                url = 'https://example.org/' + 'x' * (2048 - len('https://example.org/'))
                title, body = '😀' * 256, '😀' * MAX_BODY
                store.db.execute('INSERT INTO feeds VALUES (?,?,?)', (feed, url, title))
                store.db.execute('INSERT INTO articles VALUES (?,?,?,?,?,?,?,?,?)',
                                 (aid, feed, title, url, body, '😀' * 128, 1, 1, 0))
                self.assertEqual(store.detail(aid)['body'], body)
                self.assertEqual(store.feeds()[0]['title'], title)
                self.assertEqual(store.db.execute('SELECT search_key(body) FROM articles').fetchone()[0], body)
                # Another connection deliberately simulates a corrupt library.
                with sqlite3.connect(path) as external:
                    external.execute('UPDATE articles SET body=CAST(zeroblob(?) AS TEXT)', (8 * 1024 * 1024,))
                    external.execute('UPDATE feeds SET title=CAST(zeroblob(?) AS TEXT)', (8 * 1024 * 1024,))
                for call in (lambda: store.detail(aid), store.feeds,
                             lambda: store.db.execute('SELECT search_key(body) FROM articles').fetchone()):
                    with self.subTest(call=call), self.assertRaises(sqlite3.DataError):
                        call()
                with sqlite3.connect(path) as external:
                    self.assertEqual(external.execute('SELECT length(CAST(body AS BLOB)) FROM articles').fetchone()[0],
                                     8 * 1024 * 1024)
                    external.execute('UPDATE articles SET body=?', (body,))
                    external.execute('UPDATE feeds SET title=?', (title,))
                self.assertEqual(store.detail(aid)['body'], body)
                self.assertEqual(store.feeds()[0]['title'], title)
                self.assertFalse(store.db.in_transaction)
                self.assertEqual(store.db.getlimit(sqlite3.SQLITE_LIMIT_LENGTH), MAX_READER_ROW_BYTES)
            finally:
                store.close()
