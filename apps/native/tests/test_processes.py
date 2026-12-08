"""Offline fixtures for the read-only process snapshot."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native import processes
from apps.native.processes import read_processes, parse_stat, filter_processes, select_processes
from apps.native.process_tree import tree_rows


def stat(pid, name, rss=2, state="S", start=100):
    fields = [state] + ["0"] * 21
    fields[19] = str(start)
    fields[21] = str(rss)
    return f"{pid} ({name}) " + " ".join(fields) + "\n"


class ProcessTests(unittest.TestCase):
    def test_stat_name_and_units(self):
        self.assertEqual(parse_stat(stat(42, "A ) B\nC", 3), 42, 4096),
                         {"pid": 42, "name": "A ) B C", "state": "S", "rssBytes": 12288})

    def test_invalid_stat(self):
        for value in (stat(41, "wrong"), stat(42, "bad", -1), stat(42, "bad", state="?"), "42 (bad) S"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_stat(value, 42, 4096)

    def test_snapshot_filters_and_sort(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for pid, name, rss in ((1, "First", 4), (2, "Second", 8), (3, "Third", 8)):
                path = root / str(pid)
                path.mkdir()
                (path / "stat").write_text(stat(pid, name, rss))
            (root / "4").mkdir()
            (root / "5").mkdir()
            (root / "5" / "stat").write_text("invalid")
            (root / "6").symlink_to(root / "1", target_is_directory=True)
            result = read_processes(root, uid=os.getuid(), page_size=4096, row_limit=2)
            self.assertEqual([r["pid"] for r in result["rows"]], [2, 3])
            self.assertEqual(result["skipped"], 3)
            self.assertTrue(result["limited"])
            foreign = read_processes(root, uid=os.getuid() + 1, page_size=4096)
            self.assertEqual(foreign["rows"], [])

    def test_scan_limit_and_missing_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for pid in range(1, 4):
                (root / str(pid)).mkdir()
            self.assertTrue(read_processes(root, scan_limit=1)["limited"])
            with self.assertRaises(OSError):
                read_processes(root / "missing")

    def test_search(self):
        rows = [{"pid": 12, "name": "Blender"}, {"pid": 123, "name": "Cafe\u0301"}]
        self.assertEqual(filter_processes(rows, "BLEND"), rows[:1])
        self.assertEqual(filter_processes(rows, "123"), rows[1:])
        self.assertEqual(filter_processes(rows, "Café"), rows[1:])
        self.assertEqual(filter_processes(rows, " "), rows)
        self.assertEqual(filter_processes(rows, "missing"), [])


class Improvements(unittest.TestCase):
    def test_search_exact_pid_and_multiple_terms(self):
        rows = [dict(pid=42, name='Blender Render'), dict(pid=142, name='Blender Render'),
                dict(pid=43, name='Ｃａｆｅ\u0301 작업'), dict(pid=44, name='Blender 42')]
        self.assertEqual(filter_processes(rows, 'ＰＩＤ:４２'), rows[:1])
        self.assertEqual(filter_processes(rows, 'render BLENDER pid:142'), rows[1:2])
        self.assertEqual(filter_processes(rows, '작업 Café'), rows[2:3])
        self.assertEqual(filter_processes(rows, '42'), [rows[0], rows[1], rows[3]])
        self.assertEqual(filter_processes(rows, '   '), rows)
        for query in ('pid:', 'pid:42x', 'pid:0', 'pid:0042', 'pid:42 pid:142', 'pid:999'):
            self.assertEqual(filter_processes(rows, query), [], query)

    def test_pid_text_matches_skip_unneeded_name_normalization(self):
        rows = [dict(pid=42, name='\uff23\uff41\uff46\uff45\u0301 Stra\u00dfe', state='S'),
                dict(pid=142, name='Other', state='R'),
                dict(pid=7, name='Worker 42', state='S')]
        for query, pids, normalized_names in (
                ('pid:42 state:s 4\uff12 2', [42], []),
                ('pid:42 42 caf\u00e9 STRASSE', [42], [rows[0]['name']]),
                ('pid:42 CAF\u00c9 42 STRASSE', [42], [rows[0]['name']]),
                ('\uff14\uff12', [42, 142, 7], [rows[2]['name']]),
                ('4 2', [42, 142, 7], [rows[2]['name']]),
                ('pid:\uff14\uff12 pid:42 state:s 42', [42], []),
                ('pid:0042 42', [], []),
                ('pid:\u0664\u0662', [], []),
                ('pid:42 pid:142 42', [], []),
        ):
            with self.subTest(query=query), patch.object(
                    processes, 'search_text', wraps=processes.search_text) as normalize:
                result = filter_processes(iter(rows), query)
                self.assertEqual([row['pid'] for row in result], pids)
                self.assertEqual([call.args[0] for call in normalize.call_args_list],
                                 [query, *normalized_names])

    def test_state_filters_compose_with_name_pid_and_sort(self):
        rows = [dict(pid=i+1, name='Blender' if i < 6 else 'state:zombie', state=code, rssBytes=i)
                for i, code in enumerate(('R','S','D','Z','T','t','I','X','x','K','W','P'))]
        for query, pids in [('state:running',[1]),('상태:대기',[2]),('state:io',[3]),
                            ('ＳＴＡＴＥ：ＺＯＭＢＩＥ',[4]),('상태:정지',[5,6]),
                            ('state:idle',[7]),('state:other',[8,9,10,11,12]),
                            ('blender state:stopped pid:6',[6]),('state:t',[5,6]),
                            ('state:running state:zombie',[]),('state:',[]),('state:unknown',[]),
                            ('state:zom',[]),('상태:입출력대기',[3]),('상태:종료대기',[4])]:
            self.assertEqual([r['pid'] for r in filter_processes(rows, query)],pids,query)
        self.assertEqual([r['pid'] for r in select_processes(rows,'state:stopped','memory')],[6,5])
        self.assertIs(filter_processes(rows,'state:zombie')[0],rows[3])
        self.assertEqual(filter_processes([dict(pid=1,name='state:zombie')],'state:zombie'),[])
        self.assertEqual(filter_processes([dict(pid=1,name='other',state=None)],'state:other'),[])
        self.assertEqual(filter_processes(rows,'Blender'),rows[:6])

    def test_state_search_tree_keeps_ancestors_as_context(self):
        rows = [dict(pid=1, parentPid=0, name='root', state='S', rssBytes=1),
                dict(pid=2, parentPid=1, name='Blender', state='D', rssBytes=2),
                dict(pid=3, parentPid=1, name='Blender', state='R', rssBytes=3)]
        ids = {row['pid']: dict(uid=1000, startTicks=row['pid']) for row in rows}
        result = tree_rows(rows, ids, 'Blender 상태:입출력대기', 'memory', collapsed={1})
        self.assertEqual([(r['pid'], r['contextOnly']) for r in result], [(1,True),(2,False)])
        self.assertEqual([r['treeDepth'] for r in result], [0,1])

    def test_name_pid_sort_and_limit(self):
        rows = [dict(pid=10, name='zeta', rssBytes=99), dict(pid=3, name='Ｃａｆｅ\u0301', rssBytes=1),
                dict(pid=2, name='Café', rssBytes=3), dict(pid=1, name='Blender', rssBytes=1)]
        original = list(rows)
        self.assertEqual([r['pid'] for r in select_processes(rows, '', 'name', 3)], [1,2,3])
        self.assertEqual([r['pid'] for r in select_processes(rows, '', 'pid', 3)], [1,2,3])
        self.assertEqual([r['pid'] for r in select_processes(rows, 'café', 'pid', 1)], [2])
        self.assertEqual([r['pid'] for r in select_processes(rows, '', 'memory')], [10,2,1,3])
        self.assertEqual(rows, original)
        # Same rows with differing name and numeric ordering.
        self.assertEqual([r['pid'] for r in select_processes([dict(rows[0], name='Alpha'), *rows[1:]], '', 'name')], [10,1,2,3])

    def test_tree_name_pid_keep_parent_before_children_and_exact_pid_context(self):
        rows = [dict(pid=1, parentPid=0, name='z-root', rssBytes=1),
                dict(pid=2, parentPid=1, name='z-child', rssBytes=8),
                dict(pid=3, parentPid=1, name='a-child', rssBytes=2),
                dict(pid=42, parentPid=0, name='a-root', rssBytes=1)]
        ids = {row['pid']: dict(uid=1000, startTicks=row['pid']) for row in rows}
        self.assertEqual([r['pid'] for r in tree_rows(rows, ids, '', 'name')], [42,1,3,2])
        self.assertEqual([r['pid'] for r in tree_rows(rows, ids, '', 'pid')], [1,2,3,42])
        self.assertEqual([(r['pid'],r['contextOnly']) for r in tree_rows(rows, ids, 'pid:3', 'name')], [(1,True),(3,False)])


if __name__ == "__main__":
    unittest.main()
