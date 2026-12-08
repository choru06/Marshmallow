"""Strict JSON comparison at both native compatibility approval boundaries."""
import json
import unittest
from unittest.mock import patch

from apps.compat.core import CompatError, Plan
from apps.native import compat_center as center, files_compat as files


class ApprovalJsonTests(unittest.TestCase):
    def setUp(self):
        self.path = '/fixture/app.jar'
        self.expected = (1, 2, 3, 4, 5)
        self.plan = Plan('java', 'launch', ('/fixture/java', '-jar', self.path),
                         identities=((self.path, False, (self.path, 1, 2, 0, 0, 3, 4, 5)),))
        self.prepare_file = self.enterContext(patch.object(files, 'prepare_compat', return_value=self.plan))
        self.prepare_app = self.enterContext(patch.object(center, 'prepare_app', return_value=self.plan))
        self.execute_file = self.enterContext(patch.object(files, 'execute', return_value=7))
        self.execute_app = self.enterContext(patch.object(center, 'execute', return_value=7))

    def routes(self):
        return [(files.approval_payload(self.path, self.expected, self.plan), files.run_approved,
                 self.prepare_file, self.execute_file),
                (center.catalog_payload('a' * 32, self.plan), lambda raw: center.run_catalog_approved(raw, object()),
                 self.prepare_app, self.execute_app)]

    def rejected(self, raw, run, prepare, execute, *, before_plan=False):
        prepare.reset_mock()
        execute.reset_mock()
        with self.assertRaises(CompatError):
            run(raw)
        execute.assert_not_called()
        if before_plan:
            prepare.assert_not_called()

    def test_duplicate_top_level_and_nested_keys(self):
        for payload, run, prepare, execute in self.routes():
            top = '{"plan":{},' + payload[1:]
            nested = payload.replace('"engine":"java"', '"engine":"wine","engine":"java"')
            for raw in (top, nested):
                with self.subTest(raw=raw):
                    self.rejected(raw, run, prepare, execute, before_plan=True)

    def test_numeric_type_is_part_of_approved_identity(self):
        for payload, run, prepare, execute in self.routes():
            for index, value in ((1, True), (1, 1.0), (2, 2.0), (3, False)):
                request = json.loads(payload)
                request['plan']['identities'][0][2][index] = value
                with self.subTest(index=index, value=value):
                    self.rejected(json.dumps(request), run, prepare, execute)
            request = json.loads(payload)
            request['plan']['identities'][0][1] = 0
            self.rejected(json.dumps(request), run, prepare, execute)

    def test_nonfinite_input_rejected_before_replanning(self):
        for payload, run, prepare, execute in self.routes():
            for value in (float('nan'), float('inf'), -float('inf')):
                request = json.loads(payload)
                request['plan']['identities'][0][2][1] = value
                self.rejected(json.dumps(request), run, prepare, execute, before_plan=True)

    def test_formatting_and_key_order_do_not_change_approval(self):
        for payload, run, prepare, execute in self.routes():
            execute.reset_mock()
            self.assertEqual(run(json.dumps(json.loads(payload), sort_keys=True, indent=2)), 7)
            execute.assert_called_once_with(self.plan)

    def test_actual_argument_change_still_rejected(self):
        for payload, run, prepare, execute in self.routes():
            request = json.loads(payload)
            request['plan']['argv'].append('--unexpected')
            self.rejected(json.dumps(request), run, prepare, execute)
