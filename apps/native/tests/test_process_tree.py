"""Tree view contracts: bounded, deterministic, and never a group kill."""
import unittest
from apps.native.process_tree import tree_rows


def row(pid, parent=0, name=None, rss=1, cpu=0):
    return dict(pid=pid, parentPid=parent, name=name or f'p{pid}',
                rssBytes=rss, cpuPercent=cpu, state='S')


def identities(rows):
    return {r['pid']: {'startTicks': r['pid'], 'uid': 1000} for r in rows}


class TreeTests(unittest.TestCase):
    def test_parent_before_children_sibling_order(self):
        rows = [row(1, rss=1), row(2, 1, rss=8, cpu=1), row(3, 1, rss=2, cpu=9),
                row(4, 2, rss=99), row(5, rss=0)]
        got = tree_rows(rows, identities(rows), '', 'memory')
        self.assertEqual([(r['pid'], r['treeDepth']) for r in got], [(1,0),(2,1),(4,2),(3,1),(5,0)])
        self.assertEqual([r['pid'] for r in tree_rows(rows, identities(rows), '', 'cpu')], [1,3,2,4,5])
        self.assertEqual(got[0]['treeChildren'], 2)
        self.assertNotIn('treeDepth', rows[0])

    def test_search_includes_context_not_unrelated_siblings(self):
        rows = [row(1), row(2, 1), row(3, 2, 'Blender'), row(4, 1, 'Firefox')]
        got = tree_rows(rows, identities(rows), 'BLENDER', 'memory')
        self.assertEqual([(r['pid'], r['contextOnly']) for r in got], [(1,True),(2,True),(3,False)])
        self.assertEqual(tree_rows(rows, identities(rows), 'absent', 'memory'), [])

    def test_missing_parent_and_unverified_identity(self):
        rows = [row(1), row(2, 1), row(3, 99), row(4, 4)]
        ids = identities(rows)
        del ids[1]
        self.assertTrue(all(r['treeDepth'] == 0 for r in tree_rows(rows, ids, '', 'memory')))

    def test_newer_parent_or_other_uid_is_not_linked(self):
        rows = [row(1), row(2, 1), row(3, 1)]
        ids = identities(rows)
        ids[1]['startTicks'] = 3
        ids[3]['uid'] = 1001
        self.assertTrue(all(r['treeDepth'] == 0 for r in tree_rows(rows, ids, '', 'memory')))

    def test_cycle_is_broken_deterministically(self):
        rows = [row(1, 3), row(2, 1), row(3, 2), row(4, 3)]
        ids = {r['pid']: {'startTicks': 1, 'uid': 1000} for r in rows}
        got = tree_rows(rows, ids, '', 'memory')
        self.assertEqual([(r['pid'], r['treeDepth']) for r in got], [(1,0),(2,1),(3,2),(4,3)])
        self.assertEqual(got, tree_rows(list(reversed(rows)), ids, '', 'memory'))

    def test_deep_chain_is_iterative_and_matches_take_priority(self):
        rows = [row(i, i-1, 'target' if i == 2000 else 'parent') for i in range(1, 2001)]
        ids = identities(rows)
        got = tree_rows(rows, ids, '', 'memory')
        self.assertEqual(len(got), 512)
        self.assertEqual(got[-1]['treeDepth'], 511)
        result = tree_rows(rows, ids, 'target', 'memory', limit=4)
        self.assertEqual([r['pid'] for r in result], [1997,1998,1999,2000])
        self.assertFalse(result[-1]['contextOnly'])

    def test_matching_rows_prioritized_when_budget_exhausted(self):
        rows = [row(1), row(2, 1, 'target', rss=3), row(3, 1, 'target', rss=8)]
        got = tree_rows(rows, identities(rows), 'target', 'memory', limit=2)
        self.assertEqual([r['pid'] for r in got], [3,2])
        self.assertFalse(any(r['contextOnly'] for r in got))

    def test_tree_ranks_once_and_preserves_search_and_sibling_order(self):
        from unittest.mock import patch
        from apps.native.processes import select_processes
        rows = [row(1, name='root'), row(2, 1, 'Ｃａｆｅ\u0301 worker', rss=9, cpu=None),
                row(3, 1, 'Café worker', rss=3, cpu=8), row(4, 1, 'other', rss=20, cpu=2)]
        ids = identities(rows)
        for order, expected in (('memory', [2, 3]), ('cpu', [3, 2]),
                                ('name', [2, 3]), ('pid', [2, 3])):
            for query in ('', '  ', 'CAFÉ', 'pid:3'):
                with self.subTest(order=order, query=query), \
                        patch('apps.native.process_tree.select_processes', wraps=select_processes) as rank:
                    result = tree_rows(rows, ids, query, order, limit=3)
                    rank.assert_called_once()
                    if query == 'CAFÉ':
                        self.assertEqual([r['pid'] for r in result], [1] + expected)
                        self.assertEqual([r['contextOnly'] for r in result], [True, False, False])
                    elif query == 'pid:3':
                        self.assertEqual([r['pid'] for r in result], [1, 3])
                        self.assertTrue(result[0]['contextOnly'])
                    else:
                        self.assertEqual(result[0]['pid'], 1)
                        self.assertFalse(any(r['contextOnly'] for r in result))

    def test_sparse_search_ranks_only_hits_and_visible_context(self):
        from unittest.mock import patch
        from apps.native.processes import select_processes
        rows = [row(1, name='root'), row(2, 1, 'Ｃａｆｅ\u0301 worker', rss=9, cpu=None),
                row(3, 1, 'Café worker', rss=3, cpu=8)]
        rows.extend(row(i, 1, 'unrelated') for i in range(4, 4097))
        ids = identities(rows)
        for order, expected in (('memory', [2, 3]), ('cpu', [3, 2]),
                                ('name', [2, 3]), ('pid', [2, 3])):
            for limit in (2, 512):
                with self.subTest(order=order, limit=limit):
                    sizes = []

                    def rank(items, *args):
                        items = list(items)
                        sizes.append(len(items))
                        return select_processes(items, *args)

                    with patch('apps.native.process_tree.select_processes', side_effect=rank):
                        got = tree_rows(rows, ids, 'CAFÉ', order, limit=limit)
                    self.assertEqual([r['pid'] for r in got], expected if limit == 2 else [1] + expected)
                    self.assertEqual([r['contextOnly'] for r in got], [False, False] if limit == 2 else [True, False, False])
                    self.assertEqual(sizes, [2, 2 if limit == 2 else 3])

    def test_structured_search_normalizes_only_candidate_names(self):
        from unittest.mock import patch
        from apps.native.processes import filter_processes, search_text
        rows = [row(42, name='Ｃａｆｅ\u0301 작업'), row(142, name='Blender Render'),
                row(43, name='Blender 42')]
        rows[0]['state'] = rows[2]['state'] = 'D'
        for query, expected in [('ＰＩＤ:４２', rows[:1]), ('상태:입출력대기', [rows[0], rows[2]]),
                                ('pid:42 state:d', rows[:1]), ('pid:42 pid:43', []),
                                ('state:unknown', []), ('state:d state:s', [])]:
            with self.subTest(query=query), \
                    patch('apps.native.processes.search_text', wraps=search_text) as normalize:
                self.assertEqual(filter_processes(rows, query), expected)
                normalize.assert_called_once_with(query)
        for query in ('pid:42 CAFÉ 작업', 'CAFÉ 작업 pid:42'):
            with self.subTest(query=query), \
                    patch('apps.native.processes.search_text', wraps=search_text) as normalize:
                self.assertEqual(filter_processes(rows, query), rows[:1])
                self.assertEqual([call.args[0] for call in normalize.call_args_list], [query, rows[0]['name']])
        self.assertEqual(filter_processes(rows, '42'), rows)

    def test_broad_search_keeps_single_ranking(self):
        from unittest.mock import patch
        from apps.native.processes import select_processes
        rows = [row(i, name='worker') for i in range(1, 4097)]
        ids = identities(rows)
        for query in ('', 'worker'):
            with self.subTest(query=query), \
                    patch('apps.native.process_tree.select_processes', wraps=select_processes) as rank:
                got = tree_rows(rows, ids, query, 'pid')
                self.assertEqual([r['pid'] for r in got], list(range(1, 513)))
                rank.assert_called_once()

    def test_search_skips_unrelated_parent_checks(self):
        from unittest.mock import patch
        rows = [row(1), row(2, 1), row(3, 2, 'target')]
        rows.extend(row(i, 1) for i in range(4, 4097))
        class Measured(dict):
            def __init__(self, values):
                super().__init__(values)
                self.reads = []

            def get(self, key, default=None):
                self.reads.append(key)
                return super().get(key, default)

        ids = Measured(identities(rows))
        with patch('apps.native.process_tree.select_processes') as rank:
            self.assertEqual(tree_rows(rows, ids, 'absent', 'memory'), [])
            rank.assert_not_called()
        self.assertEqual(ids.reads, [])
        result = tree_rows(rows, ids, 'target', 'memory')
        self.assertEqual([r['pid'] for r in result], [1, 2, 3])
        self.assertTrue(set(ids.reads) <= {0, 1, 2, 3})
        self.assertLessEqual(len(ids.reads), 6)

    def test_search_resolves_cycles_beyond_the_display_budget(self):
        rows = [row(1, 3), row(2, 1), row(3, 2, 'target'), row(4, 3, 'target')]
        ids = {r['pid']: {'startTicks': 1, 'uid': 1000} for r in rows}
        for ordered in (rows, list(reversed(rows))):
            result = tree_rows(ordered, ids, 'target', 'pid', limit=4)
            self.assertEqual([r['pid'] for r in result], [1, 2, 3, 4])
            result = tree_rows(ordered, ids, 'target', 'pid', limit=2)
            self.assertEqual([(r['pid'], r['treeDepth']) for r in result], [(3, 0), (4, 1)])
            result = tree_rows(ordered, ids, 'pid:1', 'pid', limit=2)
            self.assertEqual([(r['pid'], r['treeDepth']) for r in result], [(1, 0)])

    def test_pid_index_reads_snapshot_once_and_excludes_all_duplicates(self):
        class Measured(list):
            passes = 0

            def __iter__(self):
                self.passes += 1
                return super().__iter__()

        rows = Measured([row(1), row(2, 1), row(1, name='duplicate'),
                         row(1, name='duplicate again'), row(3, 2)])
        ids = identities(list(rows))
        for query in ('', 'pid:1', 'pid:3'):
            with self.subTest(query=query):
                rows.passes = 0
                got = tree_rows(rows, ids, query, 'pid')
                self.assertEqual([(r['pid'], r['treeDepth']) for r in got],
                                 [] if query == 'pid:1' else [(2, 0), (3, 1)])
                self.assertEqual(rows.passes, 1)

    def test_root_and_self_parent_need_no_identity_reads(self):
        class Measured(dict):
            def get(self, key, default=None):
                raise AssertionError('impossible parent link must not read identities')

        rows = [row(1), row(2, 99), row(3, 3)]
        got = tree_rows(rows, Measured(), '', 'pid', collapsed={1, 3})
        self.assertEqual([(r['pid'], r['treeDepth'], r['treeChildren'], r['treeCollapsed'])
                          for r in got], [(1, 0, 0, False), (2, 0, 0, False), (3, 0, 0, False)])

    def test_state_only_filter_does_not_format_pid(self):
        from apps.native.processes import filter_processes

        class Measured(int):
            def __str__(self):
                raise AssertionError('state-only filter must not format PID')

        rows = [row(Measured(1), name='worker'), row(Measured(2), name='other')]
        rows[0]['state'] = 'D'
        self.assertEqual(filter_processes(rows, '상태:입출력대기'), rows[:1])
        self.assertEqual(filter_processes(rows, 'state:s'), rows[1:])
        self.assertEqual(filter_processes(rows, 'state:d state:s'), [])

    def test_duplicate_pid_is_not_used_for_parent_links(self):
        rows = [row(1), row(1, name='duplicate'), row(2, 1)]
        got = tree_rows(rows, identities(rows), '', 'memory')
        self.assertEqual([r['pid'] for r in got], [2])


if __name__ == '__main__':
    unittest.main()


class CollapseTests(unittest.TestCase):
    def test_collapsed_branch_and_search_override(self):
        rows = [row(1), row(2, 1), row(3, 2, 'target'), row(4)]
        ids = identities(rows)
        got = tree_rows(rows, ids, '', 'memory', collapsed={1})
        self.assertEqual([r['pid'] for r in got], [1,4])
        self.assertTrue(got[0]['treeCollapsed'])
        self.assertEqual([r['pid'] for r in tree_rows(rows, ids, 'target', 'memory', collapsed={1})], [1,2,3])

    def test_collapse_refresh_checks_only_saved_pids(self):
        from apps.native.process_tree import identity_key, current_collapses
        class Measured(dict):
            def __init__(self, rows):
                super().__init__(rows)
                self.reads = []

            def values(self):
                raise AssertionError('unrelated identities must not be traversed')

            def get(self, pid):
                self.reads.append(pid)
                return super().get(pid)

        ids = Measured({pid: dict(pid=pid, uid=1000, startTicks=pid, device=2,
                                  inode=pid, name='worker') for pid in range(1, 4097)})
        saved = {identity_key(ids[1]), identity_key(ids[2]), identity_key(ids[3])}
        ids[2] = dict(ids[2], inode=999)
        del ids[3]
        self.assertEqual(current_collapses(set(), ids), set())
        self.assertEqual(ids.reads, [])
        self.assertEqual(current_collapses(saved, ids), {identity_key(ids[1])})
        self.assertCountEqual(ids.reads, [1, 2, 3])

    def test_identity_change_drops_collapse(self):
        from apps.native.process_tree import identity_key, current_collapses
        before = dict(pid=1, uid=1000, startTicks=1, device=2, inode=3, name='test')
        key = identity_key(before)
        self.assertEqual(current_collapses({key}, {1:before}), {key})
        self.assertEqual(current_collapses({key}, {1:dict(before, startTicks=2)}), set())
        self.assertEqual(current_collapses({key}, {}), set())

    def test_large_collapsed_tree_skips_hidden_sort_keys(self):
        from unittest.mock import patch
        from apps.native import processes
        rows = [row(1, name='root')] + [row(i, 1, 'Ｃａｆｅ\u0301') for i in range(2, 4097)]
        with patch.object(processes, 'search_text', wraps=processes.search_text) as normalize:
            got = tree_rows(rows, identities(rows), '', 'name', collapsed={1})
            self.assertEqual(len(got), 1)
            self.assertEqual(got[0]['treeChildren'], 4095)
            self.assertTrue(got[0]['treeCollapsed'])
            normalize.assert_not_called()
        # Search still exposes the matching children and ignores collapse.
        self.assertEqual([r['pid'] for r in tree_rows(rows, identities(rows), 'pid:42',
                                                     'name', collapsed={1})], [1, 42])

    def test_lazy_sibling_order_and_visible_budget(self):
        rows = [row(1, rss=10), row(2, 1, rss=100), row(3, 1, rss=90),
                row(4, 3, rss=999), row(5, 3, rss=998)]
        rows.extend(row(i, 2, rss=9999) for i in range(6, 1025))
        got = tree_rows(list(reversed(rows)), identities(rows), '', 'memory', limit=4, collapsed={2})
        self.assertEqual([r['pid'] for r in got], [1, 2, 3, 4])
        self.assertEqual([r['treeChildren'] for r in got], [2, 1019, 2, 0])
        self.assertEqual([r['treeDepth'] for r in got], [0, 1, 1, 2])


class ExpandedTreeBudgetTests(unittest.TestCase):
    def test_deep_expanded_tree_does_not_rank_invisible_descendants(self):
        from unittest.mock import patch
        from apps.native import processes
        rows = [row(i, i-1, 'Ｃａｆｅ\u0301 작업') for i in range(1, 4097)]
        ids = identities(rows)
        with patch.object(processes, 'search_text', wraps=processes.search_text) as normalize:
            got = tree_rows(rows, ids, '', 'name')
        self.assertEqual([r['pid'] for r in got], list(range(1, 513)))
        self.assertEqual(got[-1]['treeDepth'], 511)
        self.assertEqual(got[-1]['treeChildren'], 1)
        normalize.assert_not_called()

    def test_expanded_budget_preserves_order_and_identity_checks(self):
        # Small visible budget with a branch whose descendants are not visited.
        # Invalid foreign/newer parents and duplicate PIDs still become roots
        # or are excluded exactly as in the old global ranking.
        rows = [row(1, rss=100), row(2, 1, rss=20), row(3, 1, rss=10)]
        rows.extend(row(i, i-1, rss=1000) for i in range(4, 4097))
        ids = identities(rows)
        for order in ('name', 'memory', 'pid', 'cpu'):
            # Compare a prefix of a complete shallow-equivalent path, using
            # the same tree with a limit that changes whether lazy mode runs.
            small = rows[:120]
            prefix = tree_rows(small, identities(small), '', order, limit=8)
            got = tree_rows(rows, ids, '', order, limit=8)
            self.assertEqual(got, prefix)
        rows.append(row(2, name='duplicate'))
        ids[3]['uid'] = 1001
        got = tree_rows(rows, ids, '', 'pid', limit=8)
        self.assertNotIn(2, [r['pid'] for r in got])
        self.assertEqual([(r['pid'], r['treeDepth']) for r in got[:3]], [(1,0),(3,0),(4,0)])
