# SPDX-License-Identifier: MIT
"""Launch and prefix approvals expire during suspend, including child dispatch."""
from dataclasses import dataclass
import time
import unittest
from unittest.mock import Mock, patch

from apps.compat import gui_launch, gui_model
from apps.compat.core import CompatError


@dataclass(frozen=True)
class LaunchPlan:
    engine: str = 'wine'
    operation: str = 'launch'
    argv: tuple = ('/wine', '/app.exe')


class ApprovalClockTests(unittest.TestCase):
    def setUp(self):
        self.now = time.monotonic()
        self.app_id = 'a' * 32
        self.plan = LaunchPlan()
        self.catalog = Mock()
        self.catalog.list.return_value = {'apps': [dict(id=self.app_id, name='App', engine='wine')]}
        self.catalog.plan.return_value = self.plan
        self.prefixes = Mock()
        self.executor = Mock(return_value=7)
        self.enterContext(patch.object(time, 'clock_gettime', side_effect=self.clock_gettime))
        self.model = gui_model.ManagerModel(self.catalog, self.prefixes, executor=self.executor)
        self.enterContext(patch.object(gui_launch, 'check_user'))
        self.identity = self.enterContext(patch.object(gui_launch, 'validate_plan_identity'))

    def clock_gettime(self, clock):
        self.assertEqual(clock, time.CLOCK_BOOTTIME)
        return self.now

    def suspend(self):
        # Advance boottime alone: the real monotonic clock barely moves.
        self.now += gui_model.APPROVAL_SECONDS + 1

    def prepare(self):
        return self.model.prepare(self.app_id, 'App', 'wine')

    def test_pending_launch_expires_after_suspend(self):
        approval = self.prepare()
        self.model.install(approval)
        self.suspend()
        with self.assertRaises(CompatError):
            self.model.consume(approval.token)
        with self.assertRaises(CompatError):
            self.model.run(approval)
        self.executor.assert_not_called()

    def test_prefix_approval_expires_after_suspend(self):
        approval = self.model.prepare_prefix('example', 'init')
        self.suspend()
        with self.assertRaises(CompatError):
            self.model.run_prefix(approval)
        self.prefixes.initialize.assert_not_called()

    def test_child_uses_same_clock_and_rejects_expired_dispatch(self):
        request = self.model.detached_request(self.prepare())
        self.assertEqual(gui_launch.launch(*request.argv[-3:], catalog=self.catalog,
                                           executor=self.executor), 7)
        self.executor.reset_mock()
        self.catalog.plan.reset_mock()
        self.suspend()
        with self.assertRaises(CompatError):
            gui_launch.launch(*request.argv[-3:], catalog=self.catalog, executor=self.executor)
        self.catalog.plan.assert_not_called()
        self.executor.assert_not_called()

    def test_suspend_during_child_revalidation_never_executes(self):
        request = self.model.detached_request(self.prepare())
        self.identity.side_effect = lambda plan: self.suspend()
        with self.assertRaises(CompatError):
            gui_launch.launch(*request.argv[-3:], catalog=self.catalog, executor=self.executor)
        self.executor.assert_not_called()
