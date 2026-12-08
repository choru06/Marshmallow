"""Public row projection and selection preserve the existing action boundary."""
import unittest
from unittest.mock import patch

from apps.native import process_view
from apps.native.process_stop import eligible


class ProcessViewTests(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(pid=i, name='worker', state='S', rssBytes=i)
                     for i in range(2, 514)]
        self.ids = {r['pid']: dict(r, uid=1000, startTicks=123) for r in self.rows}
        for name, value in (('getuid', 1000), ('geteuid', 1000), ('getpid', 3)):
            mock = patch.object(process_view.os, name, return_value=value)
            self.addCleanup(mock.stop)
            mock.start()
        self.support = patch.object(process_view, 'supported', return_value=True)
        self.support_mock = self.support.start()
        self.addCleanup(self.support.stop)

    def test_one_selection_projects_only_one_row(self):
        with patch.object(process_view, 'eligible', wraps=eligible) as check:
            result = process_view.project_selection(self.rows, self.ids, 9, 513)
            self.assertEqual(result, dict(self.rows[-1], selectionToken='9',
                                         gpuDetailAllowed=True, stopAllowed=True))
            check.assert_called_once_with(self.ids[513], 1000, {3})
        self.assertNotIn('selectionToken', self.rows[-1])

    def test_list_and_selection_are_equivalent_and_permissions_are_fresh(self):
        self.rows[2]['contextOnly'] = True
        del self.ids[5]
        self.ids[6]['uid'] = 1001
        self.ids[7]['name'] = 'pipewire'
        self.ids[8]['state'] = 'Z'
        projected = process_view.project_rows(self.rows, self.ids, 10)
        self.support_mock.assert_called_once()
        for item in projected:
            pid = item['pid']
            identity = self.ids.get(pid)
            actionable = identity is not None and not item.get('contextOnly', False)
            self.assertEqual(item['stopAllowed'], actionable and eligible(identity, 1000, {3}))
            self.assertEqual(item['gpuDetailAllowed'], actionable and identity['uid'] == 1000)
            self.assertEqual(process_view.project_selection(self.rows, self.ids, 10, pid),
                             {} if item.get('contextOnly') else item)
        self.ids.pop(513)
        result = process_view.project_selection(self.rows, self.ids, 11, 513)
        self.assertEqual(result['selectionToken'], '11')
        self.assertFalse(result['gpuDetailAllowed'])
        self.assertFalse(result['stopAllowed'])
        self.assertTrue(projected[-1]['stopAllowed'])

    def test_context_and_missing_selection_do_not_check_actions(self):
        self.rows[0]['contextOnly'] = True
        for pid in (2, 9999):
            self.assertEqual(process_view.project_selection(self.rows, self.ids, 3, pid), {})
        self.support_mock.assert_not_called()

    def test_root_mismatched_uid_and_unsupported_stop(self):
        for uid, euid, support, gpu in ((0, 0, True, False), (1000, 0, True, False),
                                       (1000, 1000, False, True)):
            with self.subTest(uid=uid, euid=euid, support=support), \
                    patch.object(process_view.os, 'getuid', return_value=uid), \
                    patch.object(process_view.os, 'geteuid', return_value=euid), \
                    patch.object(process_view, 'supported', return_value=support):
                result = process_view.project_selection(self.rows, self.ids, 3, 513)
                self.assertEqual(result['gpuDetailAllowed'], gpu)
                self.assertFalse(result['stopAllowed'])

    def test_results_are_independent_of_input_and_previous_projection(self):
        first = process_view.project_rows(self.rows, self.ids, 1)
        first[-1]['name'] = 'modified'
        self.assertEqual(process_view.project_selection(iter(self.rows), self.ids, 2, 513)['name'], 'worker')
        self.assertEqual(self.rows[-1]['name'], 'worker')
