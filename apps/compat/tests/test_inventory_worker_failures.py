# SPDX-License-Identifier: MIT
import threading
import unittest
from unittest.mock import patch

from apps.compat.inventory import flatpak_inventory


class InventoryWorkerFailureTests(unittest.TestCase):
    def setUp(self):
        self.calls = []

    def runner(self, argv):
        scope = argv[3][2:]
        self.calls.append((scope, threading.current_thread()))
        return 'ok', f'app/org.example.{scope}/x86_64/stable\n'

    def inventory(self, runner=None, **kwargs):
        return flatpak_inventory(lambda _: '/usr/bin/flatpak', runner or self.runner, **kwargs)

    def assert_complete(self, result):
        self.assertEqual(result['status'], 'snapshot')
        self.assertEqual(list(result['sources']), ['user', 'system'])
        self.assertEqual([row['engine'] for row in result['apps']], ['flatpak-user', 'flatpak-system'])
        self.assertCountEqual([scope for scope, _ in self.calls], ['user', 'system'])

    def test_worker_start_failure_falls_back_without_abandoned_query(self):
        for failure in (RuntimeError('cannot start thread'), OSError('thread resource unavailable')):
            with self.subTest(failure=failure):
                self.calls.clear()
                with patch.object(threading.Thread, 'start', side_effect=failure):
                    result = self.inventory()
                self.assert_complete(result)
                self.assertTrue(all(thread is threading.current_thread() for _, thread in self.calls))

    def test_start_failure_after_worker_began_never_executes_unapproved_query(self):
        start = threading.Thread.start
        started = []

        def fail_after_start(thread):
            start(thread)
            started.append(thread)
            raise RuntimeError('startup acknowledgement lost')

        try:
            with patch.object(threading.Thread, 'start', fail_after_start):
                result = self.inventory()
        finally:
            for thread in started:
                thread.join(timeout=2)
                self.assertFalse(thread.is_alive())
        self.assertEqual(len(started), 1)
        self.assert_complete(result)
        self.assertTrue(all(thread is threading.current_thread() for _, thread in self.calls))

    def test_query_failure_preserves_other_scope(self):
        for failed in ('user', 'system'):
            for error in (OSError('read error'), ValueError('invalid result'), RuntimeError('service failed')):
                with self.subTest(failed=failed, error=error):
                    self.calls.clear()
                    def run(argv):
                        result = self.runner(argv)
                        if argv[3] == '--' + failed:
                            raise error
                        return result
                    result = self.inventory(run)
                    other = 'system' if failed == 'user' else 'user'
                    self.assertEqual(result['status'], 'partial-or-unavailable')
                    self.assertEqual(result['sources'][failed], {'status': 'query-failed'})
                    self.assertEqual(result['sources'][other]['status'], 'ok')
                    self.assertEqual([row['engine'] for row in result['apps']], ['flatpak-' + other])
                    self.assertCountEqual([scope for scope, _ in self.calls], ['user', 'system'])

    def test_fallback_keeps_successful_scope_even_when_other_fails(self):
        def run(argv):
            result = self.runner(argv)
            if argv[3] == '--system':
                raise OSError('system unavailable')
            return result
        with patch.object(threading.Thread, 'start', side_effect=RuntimeError('cannot start thread')):
            result = self.inventory(run)
        self.assertEqual(result['sources']['system'], {'status': 'query-failed'})
        self.assertEqual([row['engine'] for row in result['apps']], ['flatpak-user'])
        self.assertCountEqual([scope for scope, _ in self.calls], ['user', 'system'])

    def test_single_scope_never_starts_worker_and_failure_is_structured(self):
        def run(argv):
            self.runner(argv)
            raise OSError('read error')
        with patch.object(threading.Thread, 'start') as start:
            result = self.inventory(run, scopes=('system',))
        start.assert_not_called()
        self.assertEqual(result['sources'], {'system': {'status': 'query-failed'}})
        self.assertEqual(result['apps'], [])
        self.assertEqual([scope for scope, _ in self.calls], ['system'])

    def test_normal_reads_still_overlap_and_merge_in_scope_order(self):
        barrier = threading.Barrier(2)
        def run(argv):
            barrier.wait(timeout=2)
            return self.runner(argv)
        self.assert_complete(self.inventory(run))


if __name__ == '__main__':
    unittest.main()
