# SPDX-License-Identifier: MIT
"""Read-only runtime inventory must not publish expired observations."""
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from apps.compat import inventory

RUNNING = 'Session: RUNNING\nContainer: RUNNING\n'
RECORD = 'Name: 한글 앱\npackageName: com.example.app\ncategories:\n'


class InventoryDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.boot = 100.0
        self.addCleanup(patch.stopall)
        patch.object(inventory.time, 'clock_gettime', side_effect=lambda _: self.boot).start()
        patch.object(inventory.time, 'monotonic', return_value=10.0).start()
        patch.object(inventory.os, 'geteuid', return_value=1000).start()

    def child(self):
        process = Mock()
        process.poll.return_value = 0
        process.wait.return_value = 0
        selector = Mock()
        selector.__enter__ = Mock(return_value=selector)
        selector.__exit__ = Mock(return_value=False)
        patch.object(inventory.subprocess, 'Popen', return_value=process).start()
        patch.object(inventory.selectors, 'DefaultSelector', return_value=selector).start()
        return process, selector

    def test_expired_after_readiness_never_reads_or_returns_stdout(self):
        process, selector = self.child()
        def select(timeout):
            self.boot += 10
            return [True]
        selector.select.side_effect = select
        with patch.object(inventory.os, 'read', side_effect=[b'ok\n', b'']) as read:
            self.assertEqual(inventory.bounded_query(('fixture',)), ('timeout', ''))
            read.assert_not_called()
        process.stdout.close.assert_called_once_with()

    def test_empty_poll_slice_does_not_mean_deadline_expired(self):
        process, selector = self.child()
        selector.select.side_effect = [[], [True], [True]]
        with patch.object(inventory.os, 'read', side_effect=[b'ok\n', b'']):
            self.assertEqual(inventory.bounded_query(('fixture',)), ('ok', 'ok\n'))
        self.assertEqual(selector.select.call_count, 3)
        self.assertLessEqual(selector.select.call_args_list[0].args[0], .25)
        process.stdout.close.assert_called_once_with()

    def test_expiry_during_child_exit_is_not_success(self):
        process, selector = self.child()
        selector.select.return_value = [True]
        def wait(**kwargs):
            self.boot += 10
            return 0
        process.wait.side_effect = wait
        with patch.object(inventory.os, 'read', side_effect=[b'ok\n', b'']):
            self.assertEqual(inventory.bounded_query(('fixture',)), ('timeout', ''))

    def test_wait_slice_can_retry_before_deadline(self):
        process, selector = self.child()
        selector.select.return_value = [True]
        process.wait.side_effect = [subprocess.TimeoutExpired('fixture', .25), 0]
        with patch.object(inventory.os, 'read', side_effect=[b'ok\n', b'']):
            self.assertEqual(inventory.bounded_query(('fixture',)), ('ok', 'ok\n'))
        self.assertEqual(process.wait.call_count, 2)

    def test_android_budget_cannot_be_multiplied_by_three_queries(self):
        calls = []
        def runner(argv):
            calls.append(argv)
            self.boot += 4.1
            return 'ok', RECORD if argv[-1] == 'list' else RUNNING
        result = inventory.android_inventory(lambda _: '/usr/bin/waydroid', runner)
        self.assertEqual(result['status'], 'timeout')
        self.assertEqual(result['apps'], [])
        self.assertEqual(len(calls), 2)

    def test_android_final_status_after_expiry_discards_list(self):
        calls = []
        def runner(argv):
            calls.append(argv)
            self.boot += 3
            return 'ok', RECORD if argv[-1] == 'list' else RUNNING
        result = inventory.android_inventory(lambda _: '/usr/bin/waydroid', runner)
        self.assertEqual(result['status'], 'session-changed-or-unknown')
        self.assertEqual(result['session_status'], 'timeout')
        self.assertEqual(result['apps'], [])
        self.assertEqual(len(calls), 3)

    def test_production_runner_gets_remaining_budget(self):
        timeouts = []
        def runner(argv, *, timeout):
            timeouts.append(timeout)
            self.boot += 3
            return 'ok', RECORD if argv[-1] == 'list' else RUNNING
        with patch.object(inventory, 'bounded_query', side_effect=runner):
            result = inventory.android_inventory(lambda _: '/usr/bin/waydroid')
        self.assertEqual(timeouts, [4., 4., 2.])
        self.assertEqual(result['status'], 'session-changed-or-unknown')
        self.assertEqual(result['apps'], [])

    def test_android_expiry_during_parsing_discards_list(self):
        def parse(raw):
            self.boot += 9
            return [{'target': 'com.example.app'}], 0
        with patch.object(inventory, 'parse_android_apps', side_effect=parse):
            result = inventory.android_inventory(lambda _: '/usr/bin/waydroid',
                lambda argv: ('ok', RECORD if argv[-1] == 'list' else RUNNING))
        self.assertEqual(result['status'], 'session-changed-or-unknown')
        self.assertEqual(result['apps'], [])

    def test_android_normal_three_stage_gate_unchanged(self):
        calls = []
        def runner(argv):
            calls.append(argv)
            self.boot += 1
            return 'ok', RECORD if argv[-1] == 'list' else RUNNING
        result = inventory.android_inventory(lambda _: '/usr/bin/waydroid', runner)
        self.assertEqual(result['status'], 'reported-apps')
        self.assertEqual(result['apps'][0]['target'], 'com.example.app')
        self.assertEqual([argv[-1] for argv in calls], ['status', 'list', 'status'])


class InventoryRealChildTests(unittest.TestCase):
    def test_real_output_and_limits(self):
        with patch.object(inventory.os, 'geteuid', return_value=1000):
            query = inventory.bounded_query
            self.assertEqual(query((sys.executable, '-c', "print('ok')")), ('ok', 'ok\n'))
            self.assertEqual(query((sys.executable, '-c', "print('a'*10000)"), limit=64)[0], 'output-limit')
            self.assertEqual(query((sys.executable, '-c', 'import time; time.sleep(4)'), timeout=.1)[0], 'timeout')
            self.assertEqual(query((sys.executable, '-c', 'import os,time; os.close(1); time.sleep(4)'), timeout=.1)[0], 'timeout')
            self.assertEqual(query((sys.executable, '-c', "import os; os.write(1,b'\\xff')"))[0], 'invalid-output')
            self.assertEqual(query((sys.executable, '-c', 'raise SystemExit(2)'))[0], 'query-failed')


if __name__ == '__main__':
    unittest.main()
