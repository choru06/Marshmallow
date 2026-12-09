"""Precision alignment and distribution retain actual card sizes and selection bounds."""
import random
import tempfile
import unittest
from pathlib import Path

from apps.native.board_core import BoardStore, geometry, layout_positions


class PrecisionLayoutTests(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(id='a', x=80, y=20, size=121), dict(id='b', x=400, y=500, size=240),
                     dict(id='c', x=1000, y=1100, size=320), dict(id='d', x=1601, y=1701, size=200)]

    def test_align_remaining_edges_and_centers(self):
        for mode, axis in [('right', 'x'), ('bottom', 'y'), ('center-x', 'x'), ('center-y', 'y')]:
            with self.subTest(mode=mode):
                low = min(r[axis] for r in self.rows)
                high = max(r[axis] + r['size'] for r in self.rows)
                other = 'y' if axis == 'x' else 'x'
                i = 0 if axis == 'x' else 1
                positions = layout_positions(self.rows, mode)
                for r, point in zip(self.rows, positions):
                    geometry(*point, r['size'])
                    self.assertEqual(point[1-i], r[other])
                    if mode in ('right', 'bottom'):
                        self.assertEqual(point[i] + r['size'], high)
                    else:
                        self.assertLessEqual(abs(2 * point[i] + r['size'] - low - high), 1)

    def test_distribution_bounds_gap_and_axis_with_mixed_sizes(self):
        for mode, axis in [('distribute-x', 'x'), ('distribute-y', 'y')]:
            i = 0 if axis == 'x' else 1
            other = 'y' if i == 0 else 'x'
            rows = self.rows[::-1]
            positions = layout_positions(rows, mode)
            pairs = sorted(zip(rows, positions), key=lambda pair: pair[1][i])
            gaps = [b[1][i] - a[1][i] - a[0]['size'] for a, b in zip(pairs, pairs[1:])]
            self.assertGreaterEqual(min(gaps), 0)
            self.assertLessEqual(max(gaps) - min(gaps), 1)
            self.assertEqual(pairs[0][1][i], min(r[axis] for r in rows))
            self.assertEqual(pairs[-1][1][i] + pairs[-1][0]['size'], max(r[axis]+r['size'] for r in rows))
            for r, point in pairs:
                geometry(*point, r['size'])
                self.assertEqual(point[1-i], r[other])
            changed = [dict(r, x=p[0], y=p[1]) for r,p in zip(rows, positions)]
            self.assertEqual(layout_positions(changed, mode), positions)

    def test_insufficient_span_and_small_selection(self):
        for mode in ('distribute-x','distribute-y'):
            with self.assertRaisesRegex(ValueError, 'layout-needs-three'):
                layout_positions(self.rows[:2], mode)
            with self.assertRaisesRegex(ValueError, 'layout-insufficient-span'):
                layout_positions([dict(r,x=0,y=0) for r in self.rows], mode)

    def test_seeded_geometry_and_permutation_invariants(self):
        rng = random.Random(41)
        for _ in range(500):
            rows = [dict(id=str(i), x=rng.randrange(3377), y=rng.randrange(3377), size=rng.randint(120,720))
                    for i in range(rng.randint(3,12))]
            for mode in ('right','bottom','center-x','center-y','distribute-x','distribute-y'):
                try:
                    positions = layout_positions(rows, mode)
                except ValueError as e:
                    self.assertEqual(str(e), 'layout-insufficient-span')
                    self.assertTrue(mode.startswith('distribute'))
                    continue
                self.assertEqual(layout_positions(rows[::-1],mode),positions[::-1])
                for r,point in zip(rows,positions):
                    geometry(*point,r['size'])

    def test_database_arrange_undo_redo_and_conflict(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        store = BoardStore(Path(folder) / 'private/board.sqlite3')
        self.addCleanup(store.close)
        board = store.create('Test')
        for i,row in enumerate(self.rows):
            store.db.execute('INSERT INTO cards VALUES (?,?,1,?,?,?,?,?,?)',
                             (str(i)*32,board,row['id'],'group',row['x'],row['y'],row['size'],b'preview'))
        def snapshot():
            return store.cards(board)
        def geometry_snapshot(rows):
            return [(r['x'],r['y'],r['size'],r['preview'],r['groupName']) for r in rows]
        before = snapshot()
        expected = [(r['id'],r['revision']) for r in before]
        undo = store.arrange(board,expected,'distribute-x')
        after = snapshot()
        self.assertNotEqual(geometry_snapshot(after),geometry_snapshot(before))
        with self.assertRaisesRegex(ValueError,'conflict'):
            store.arrange(board,expected,'bottom')
        self.assertEqual(snapshot(),after)
        redo = store.restore_layout(board,undo)
        self.assertEqual(geometry_snapshot(snapshot()),geometry_snapshot(before))
        store.restore_layout(board,redo)
        self.assertEqual(geometry_snapshot(snapshot()),geometry_snapshot(after))
