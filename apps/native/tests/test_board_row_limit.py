"""Bound corrupt stored board records without changing the valid preview limit."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from apps.native import board_core as core


class BoardRowLimitTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / 'private' / 'board.db'
        self.store = core.BoardStore(self.path)
        self.addCleanup(self.store.close)
        self.board = self.store.create('😀' * 80)
        self.preview = b'x' * core.MAX_PREVIEW
        self.store.add(self.board, [('😀' * 256, self.preview)])
        self.card = self.store.cards(self.board)[0]['id']
        self.store.edit(self.board, self.card, 1, 0, 0, 240, '😀' * 80)

    def test_maximum_and_legacy(self):
        self.assertEqual(self.store.cards(self.board)[0]['preview'], self.preview)
        self.assertEqual(self.store.card_snapshot(self.board)[1], {self.card: self.preview})
        self.assertEqual(self.store.boards()[0]['name'], '😀' * 80)
        legacy = '😀' * core.MAX_PREVIEW
        self.store.db.execute('UPDATE cards SET preview=?', (legacy,))
        self.assertEqual(self.store.cards(self.board)[0]['preview'], legacy)
        with self.assertRaisesRegex(ValueError, 'card-limit'):
            self.store.card_snapshot(self.board)
        self.assertFalse(self.store.db.in_transaction)

    def test_corrupt_fields(self):
        cases = (
            ('boards', 'name', '😀' * 80, self.store.boards),
            ('cards', 'name', '😀' * 256, lambda: self.store.card_snapshot(self.board)),
            ('cards', 'groupName', '😀' * 80, lambda: self.store.cards(self.board)),
            ('cards', 'preview', self.preview, lambda: self.store.cards(self.board)),
        )
        for table, field, good, query in cases:
            with self.subTest(table=table, field=field):
                bad = (b'x' if field == 'preview' else 'x') * (8 * 1024 * 1024)
                with closing(sqlite3.connect(self.path, isolation_level=None)) as external:
                    external.execute(f'UPDATE {table} SET {field}=?', (bad,))
                    try:
                        with self.assertRaises(sqlite3.DataError):
                            query()
                        self.assertFalse(self.store.db.in_transaction)
                        self.assertEqual(external.execute(
                            f'SELECT length({field}) FROM {table}').fetchone()[0], len(bad))
                    finally:
                        external.execute(f'UPDATE {table} SET {field}=?', (good,))
        self.assertEqual(self.store.card_snapshot(self.board)[1], {self.card: self.preview})
        self.assertEqual(self.store.db.getlimit(sqlite3.SQLITE_LIMIT_LENGTH),
                         core.MAX_BOARD_ROW_BYTES)
