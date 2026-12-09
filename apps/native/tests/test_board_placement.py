"""Exact placement ordering, collision boundaries and crowded fallback."""
import random
import unittest
from apps.native import board_core as core


def row(x, y, size):
    return dict(x=x, y=y, size=size)


def reference(existing, count):
    occupied = [(r['x'], r['y'], r['size']) for r in existing]
    limit = core.WORLD - 272
    def free(x, y):
        return all(x+264 <= ox or ox+side+24 <= x or y+264 <= oy or oy+side+24 <= y
                   for ox, oy, side in occupied)
    grid = ((x,y) for y in range(32,limit+1,264) for x in range(32,limit+1,264))
    result = []
    for _ in range(count):
        p = next((p for p in grid if free(*p)), None)
        if p is None:
            xs = sorted({32, *(x+s+24 for x,_,s in occupied if 32 <= x+s+24 <= limit)})
            ys = sorted({32, *(y+s+24 for _,y,s in occupied if 32 <= y+s+24 <= limit)})
            p = next(((x,y) for y in ys for x in xs if free(x,y)), None)
        if p is None:
            raise ValueError('board-space')
        result.append(p)
        occupied.append((*p,240))
    return result


def outcome(fn, rows, count):
    try:
        return fn(rows, count)
    except ValueError as error:
        return str(error)


class PlacementTests(unittest.TestCase):
    def test_open_intervals_keep_exact_gap_boundaries(self):
        xs = [31,32,33,295,296,297,559,560,561]
        occupied = [(296,296,240)]
        expected = [sum(1<<i for i,x in enumerate(xs) if 32 < x < 560 and 32 < y < 560) for y in xs]
        self.assertEqual(core._blocked_positions(xs,xs,occupied,240,24),expected)

    def test_seeded_exact_reference(self):
        rng = random.Random(53)
        for _ in range(2500):
            rows = []
            for _ in range(rng.randrange(65)):
                side = rng.randrange(120,721)
                rows.append(row(rng.randrange(4097-side),rng.randrange(4097-side),side))
            count = rng.randrange(17)
            self.assertEqual(outcome(core.insertion_positions,rows,count),outcome(reference,rows,count))

    def test_successful_edge_fallback_and_full_board(self):
        rng = random.Random(653)
        for _ in range(98):
            rows = []
            for _ in range(rng.randrange(40,61)):
                side = rng.randrange(450,721)
                rows.append(row(rng.randrange(4097-side),rng.randrange(4097-side),side))
        expected = reference(rows,16)
        self.assertEqual(len(rows),48)
        self.assertTrue(any((x-32)%264 or (y-32)%264 for x,y in expected))
        self.assertEqual(core.insertion_positions(rows,16),expected)
        full = [row(i%6*675,i//6*675,720) for i in range(36)]
        with self.assertRaisesRegex(ValueError,'board-space'):
            core.insertion_positions(full,1)

    def test_validates_geometry_even_when_count_is_zero(self):
        for bad in [row(-1,0,240),row(0,0,119),row(True,0,240),row(4000,0,240)]:
            with self.assertRaisesRegex(ValueError,'invalid-geometry'):
                core.insertion_positions([bad],0)


if __name__ == '__main__':
    unittest.main()
