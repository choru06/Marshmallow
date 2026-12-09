"""Real SQLite snapshot tests for metadata-only board refresh."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from apps.native.board_core import BoardStore


class BoardSnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'private/board.sqlite3'
        self.store = BoardStore(self.path)
        self.addCleanup(self.store.close)
        self.board = self.store.create('Board')
        self.store.add(self.board, [('A', b'first'), ('B', b'second')])

    def test_metadata_only_after_local_edit(self):
        rows, payloads, version = self.store.card_snapshot(self.board)
        self.assertEqual(set(payloads.values()), {b'first', b'second'})
        card = rows[0]
        self.store.edit(self.board, card['id'], card['revision'], 48, 64, 240, 'group')
        trace = []
        self.store.db.set_trace_callback(trace.append)
        try:
            current, missing, current_version = self.store.card_snapshot(self.board, payloads, version)
        finally:
            self.store.db.set_trace_callback(None)
        self.assertEqual(missing, {})
        self.assertEqual(current_version, version)
        self.assertEqual((current[0]['x'], current[0]['groupName']), (48, 'group'))
        self.assertFalse(any('SELECT id,preview FROM' in sql for sql in trace))
        self.assertEqual(current, [{k: v for k, v in row.items() if k != 'preview'}
                                   for row in self.store.cards(self.board)])

    def test_only_missing_payloads_and_external_invalidation(self):
        rows, payloads, version = self.store.card_snapshot(self.board)
        first, second = (row['id'] for row in rows)
        _, missing, _ = self.store.card_snapshot(self.board, [first], version)
        self.assertEqual(missing, {second: b'second'})
        with closing(sqlite3.connect(self.path, isolation_level=None)) as other:
            other.execute('UPDATE cards SET preview=? WHERE id=?', (b'new', first))
        _, refreshed, updated = self.store.card_snapshot(self.board, payloads, version)
        self.assertNotEqual(updated, version)
        self.assertEqual(refreshed, {first: b'new', second: b'second'})

    def test_cached_invalid_payload_is_rejected_and_rolled_back(self):
        rows, payloads, version = self.store.card_snapshot(self.board)
        self.store.db.execute('UPDATE cards SET preview=? WHERE id=?', ('not a blob', rows[0]['id']))
        with self.assertRaisesRegex(ValueError, 'card-limit'):
            self.store.card_snapshot(self.board, payloads, version)
        self.assertFalse(self.store.db.in_transaction)

    def test_external_wal_commit_does_not_relabel_held_snapshot(self):
        self.store.db.execute('PRAGMA journal_mode=WAL')
        rows, payloads, version = self.store.card_snapshot(self.board)
        first = rows[0]['id']
        with closing(sqlite3.connect(self.path, isolation_level=None)) as other:
            changed = []
            def update(sql):
                if 'PRAGMA data_version' in sql and not changed:
                    changed.append(True)
                    other.execute('UPDATE cards SET preview=? WHERE id=?', (b'new', first))
            self.store.db.set_trace_callback(update)
            try:
                _, cached, held = self.store.card_snapshot(self.board, payloads, version)
            finally:
                self.store.db.set_trace_callback(None)
        self.assertEqual(changed, [True])
        self.assertEqual(cached, {})
        self.assertEqual(held, version)
        _, refreshed, current = self.store.card_snapshot(self.board, payloads, held)
        self.assertNotEqual(current, held)
        self.assertEqual(refreshed[first], b'new')
