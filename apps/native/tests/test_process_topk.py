import heapq
import random
import unittest
from unittest.mock import patch
from apps.native.processes import filter_processes, search_text, select_processes


class ProcessTopKTests(unittest.TestCase):
    def test_small_rank_uses_heap_and_preserves_stable_order(self):
        rng = random.Random(337)
        rows = [dict(pid=i, name=f'Ｃａｆｅ\u0301 작업 {rng.randrange(50)}',
                     rssBytes=rng.randrange(32), cpuPercent=rng.choice([None, 0, 15, 80]),
                     state=rng.choice(['R', 'S'])) for i in range(1, 4097)]
        rng.shuffle(rows)
        rows.insert(0, dict(rows[0], tag='duplicate key'))
        keys = {'memory': lambda r: (-r['rssBytes'], r['pid']),
                'cpu': lambda r: (r['cpuPercent'] is None, -(r['cpuPercent'] or 0), r['pid']),
                'name': lambda r: (search_text(r['name']), r['pid']),
                'pid': lambda r: r['pid']}
        for order, key in keys.items():
            with self.subTest(order=order):
                expected = sorted(rows, key=key)[:64]
                with patch.object(heapq, 'nsmallest', wraps=heapq.nsmallest) as top:
                    self.assertEqual(select_processes(iter(rows), '', order, 64), expected)
                    self.assertEqual(top.call_count, int(order != 'pid'))
                for source in (rows, sorted(rows, key=key), sorted(rows, key=key, reverse=True)):
                    for query in ('', 'state:s', 'café 작업', 'pid:42', 'missing'):
                        for limit in (1, 16, 64, 512, 0, -1):
                            expected = sorted(filter_processes(source, query), key=key)[:limit]
                            self.assertEqual(select_processes(iter(source), query, order, limit), expected)
                if order != 'pid':
                    with patch.object(heapq, 'nsmallest', side_effect=AssertionError('monotonic input')):
                        self.assertEqual(select_processes(sorted(rows, key=key, reverse=True), '', order, 64),
                                         sorted(sorted(rows, key=key, reverse=True), key=key)[:64])
