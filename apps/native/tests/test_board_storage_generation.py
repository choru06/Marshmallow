"""Retired reference stores may not expose previews or commit card edits."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest

from apps.native.board_core import BoardStore

CARD = 'a' * 32


def seed(store, name):
    board = store.create(name)
    with store.transaction():
        store.db.execute('INSERT INTO cards VALUES (?,?,1,?,?,?,?,?,?)',
                         (CARD, board, 'reference', '', 0, 0, 240, b'preview'))
    return board


class BoardStorageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / 'private' / 'boards.sqlite3'
        self.store = self.enterContext(closing(BoardStore(self.path)))
        self.board = seed(self.store, 'old')
        _, _, self.version = self.store.card_snapshot(self.board)

    def reads(self):
        return (self.store.boards, lambda: self.store.cards(self.board),
                lambda: self.store.card_snapshot(self.board),
                lambda: self.store.card_snapshot(self.board, (CARD,), self.version))

    def assert_retired(self):
        for action in self.reads() + (lambda: self.store.create('bad'),
                lambda: self.store.rename(self.board, 'old', 'bad'),
                lambda: self.store.edit(self.board, CARD, 1, 10, 20, 240, 'bad'),
                lambda: self.store.remove(self.board, CARD, 1),
                lambda: self.store.remove_board(self.board)):
            with self.assertRaisesRegex(ValueError, 'unsafe-storage', msg=str(action)):
                action()
        self.assertFalse(self.store.db.in_transaction)

    def test_replaced_store_never_resumes(self):
        retired = self.path.with_name('retired.sqlite3')
        self.path.rename(retired)
        with closing(BoardStore(self.path)) as fresh:
            new = seed(fresh, 'new')
            self.assert_retired()
            self.assertEqual(fresh.boards()[0]['name'], 'new')
            self.assertEqual(fresh.cards(new)[0]['revision'], 1)
        self.path.unlink()
        retired.rename(self.path)
        self.assert_retired()
        with closing(BoardStore(self.path)) as fresh:
            self.assertEqual(fresh.boards()[0]['name'], 'old')
            self.assertEqual(fresh.cards(self.board)[0]['revision'], 1)

    def test_permissions_and_parent_replacement(self):
        self.path.chmod(0o644)
        self.assert_retired()
        self.path.chmod(0o600)
        self.assert_retired()
        with closing(BoardStore(self.path)) as current:
            self.path.parent.rename(self.root / 'retired')
            with closing(BoardStore(self.path)) as fresh:
                seed(fresh, 'new')
                with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                    current.card_snapshot(self.board)
                self.assertEqual(fresh.boards()[0]['name'], 'new')

    def test_precommit_retirement_rolls_back(self):
        with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
            with self.store.transaction():
                self.store.db.execute('UPDATE cards SET revision=2,x=20')
                self.path.chmod(0o644)
        self.assertFalse(self.store.db.in_transaction)
        self.path.chmod(0o600)
        with closing(BoardStore(self.path)) as fresh:
            self.assertEqual((fresh.cards(self.board)[0]['revision'], fresh.cards(self.board)[0]['x']), (1, 0))

    def test_each_read_rechecks_after_sql_even_with_cached_preview(self):
        for i in range(len(self.reads())):
            with self.subTest(read=i):
                self.store.close()
                self.path.chmod(0o600)
                self.store = BoardStore(self.path)
                self.addCleanup(self.store.close)
                def retire(sql):
                    if sql.lstrip().upper().startswith('SELECT'):
                        self.path.chmod(0o644)
                self.store.db.set_trace_callback(retire)
                with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                    self.reads()[i]()
                self.assertFalse(self.store.db.in_transaction)
                self.path.chmod(0o600)

    def test_live_other_connection_and_cached_preview_contract(self):
        rows, payloads, version = self.store.card_snapshot(self.board)
        self.assertEqual(payloads, {CARD: b'preview'})
        self.assertEqual(self.store.card_snapshot(self.board, (CARD,), version), (rows, {}, version))
        with self.store.transaction():
            self.assertEqual(self.store.boards()[0]['id'], self.board)
            with closing(BoardStore(self.path)) as other:
                self.assertEqual(other.cards(self.board)[0]['preview'], b'preview')
        with closing(BoardStore(self.path)) as other:
            other.edit(self.board, CARD, 1, 10, 20, 240, 'new')
        rows, payloads, new_version = self.store.card_snapshot(self.board, (CARD,), version)
        self.assertEqual((rows[0]['revision'], rows[0]['x']), (2, 10))
        self.assertNotEqual(new_version, version)
        self.assertEqual(payloads, {CARD: b'preview'})
