import unittest
import tempfile
from pathlib import Path
from apps.native.board_core import BoardStore, insertion_positions


def rows_at(xs, ys):
    return [dict(x=x, y=y, size=720) for y in ys for x in xs]


class PlacementTests(unittest.TestCase):
    def test_default_grid_and_occupied_card_area(self):
        self.assertEqual(insertion_positions([], 3), [(32, 32), (296, 32), (560, 32)])
        existing = [dict(x=100, y=100, size=720)]
        self.assertEqual(insertion_positions(existing, 2), [(1088, 32), (1352, 32)])

    def test_off_grid_gap_and_exhaustion(self):
        ys = [0, 720, 1440, 2160, 2880, 3376]
        rows = rows_at([0, 720, 1740, 2460, 3180, 3376], ys)
        self.assertEqual(insertion_positions(rows, 1), [(1464, 32)])
        with self.assertRaisesRegex(ValueError, 'board-space'):
            insertion_positions(rows_at([0, 720, 1440, 2160, 2880, 3376], ys), 1)

    def test_import_atomic_and_existing_cards_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = BoardStore(Path(tmp) / 'private' / 'boards.sqlite3')
            try:
                board = store.create('A')
                store.add(board, [('old', b'old')])
                store.db.execute('UPDATE cards SET x=100,y=100,size=720 WHERE board=?', (board,))
                before = store.cards(board)
                store.add(board, [('new', b'new'), ('another', b'new')])
                self.assertEqual(store.cards(board)[:1], before)
                self.assertEqual([(r['x'], r['y']) for r in store.cards(board)[1:]], [(1088,32),(1352,32)])
                before = store.cards(board)
                with self.assertRaisesRegex(ValueError, 'image-limit'):
                    store.add(board, [('valid', b'yes'), ('invalid', b'')])
                self.assertEqual(store.cards(board), before)
                store.db.execute('DELETE FROM cards WHERE board=?', (board,))
                for i, row in enumerate(rows_at([0,720,1440,2160,2880,3376], [0,720,1440,2160,2880,3376])):
                    store.db.execute('INSERT INTO cards VALUES (?,?,1,?,?,?,?,?,?)',
                                     (f'{i:032x}', board, 'full', '', row['x'], row['y'], row['size'], b'x'))
                before = store.cards(board)
                with self.assertRaisesRegex(ValueError, 'board-space'):
                    store.add(board, [('new', b'new')])
                self.assertEqual(store.cards(board), before)
            finally:
                store.close()
