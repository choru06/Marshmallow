"""Exact PID constraints preserve the Linux snapshot search contract."""
import unittest
from unittest.mock import patch

from apps.native import processes


class PidSearchTests(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(pid=i, name='worker', state='S') for i in range(1, 4097)]
        self.target = self.rows[41]
        self.target.update(name='Ｃａｆｅ\u0301 작업 123', state='D')

    def test_exact_pid_and_mixed_constraints(self):
        for query in ('pid:42', 'ＰＩＤ:４２', 'pid:42 pid:42', 'pid:42 4 2',
                      'pid:42 CAFÉ 작업', 'state:d pid:42 123', 'pid:42 상태:입출력대기'):
            with self.subTest(query=query):
                self.assertEqual(processes.filter_processes(self.rows, query), [self.target])
        for query in ('pid:42 state:s', 'pid:42 missing', 'pid:42 pid:43'):
            self.assertEqual(processes.filter_processes(self.rows, query), [])

    def test_impossible_pid_does_not_consume_snapshot(self):
        def forbidden():
            raise AssertionError('impossible PID scanned rows')
            yield
        for query in ('pid:', 'pid:0', 'pid:0042', 'pid:-42', 'pid:+42',
                      'pid:٤٢', 'pid:2147483648', 'pid:' + '9' * 120):
            with self.subTest(query=query):
                self.assertEqual(processes.filter_processes(forbidden(), query), [])

    def test_exact_constraint_never_converts_unrelated_pids_to_text(self):
        # Python's module-level str lookup is used for the old per-row conversion.
        with patch.object(processes, 'str', wraps=str, create=True) as convert:
            self.assertEqual(processes.filter_processes(self.rows, 'pid:42'), [self.target])
            convert.assert_not_called()

    def test_name_normalization_only_for_eligible_pid(self):
        with patch.object(processes, 'search_text', wraps=processes.search_text) as normalize:
            self.assertEqual(processes.filter_processes(iter(self.rows), 'pid:42 state:d CAFÉ 작업'), [self.target])
            self.assertEqual([call.args[0] for call in normalize.call_args_list],
                             ['pid:42 state:d CAFÉ 작업', self.target['name']])

    def test_unstructured_search_keeps_pid_substrings(self):
        self.assertEqual(processes.filter_processes(self.rows[:45], '42'), [self.target])
        self.assertEqual(processes.filter_processes(self.rows, 'state:d'), [self.target])
        self.assertEqual(processes.filter_processes(self.rows, ''), self.rows)
