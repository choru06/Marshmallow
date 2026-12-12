"""Elapsed approval deadlines, including suspend and final validation."""
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mallow_agent import core


class ApprovalExpiryTests(unittest.TestCase):
    def test_default_clock_expires_during_suspend(self):
        # Model a Linux suspend: elapsed boot time advances, monotonic time
        # does not. The original default clock remains far before expiration.
        now = time.monotonic()
        elapsed = [now]
        with patch.object(core.time, 'clock_gettime', side_effect=lambda clock: elapsed[0]):
            runtime = core.Runtime()
            before = runtime.snapshot()
            proposal = runtime.chat('jelly')['proposal']
            elapsed[0] += core.TTL + 1
            with self.assertRaisesRegex(core.Rejected, 'proposal-unavailable'):
                runtime.accept(proposal['id'], 0)
            self.assertEqual(runtime.snapshot(), before)
            with self.assertRaisesRegex(core.Rejected, 'nothing-to-undo'):
                runtime.undo(0)

    def test_expiry_during_final_validation_consumes_only_expired_proposal(self):
        now = [0]
        runtime = core.Runtime(clock=lambda: now[0])
        before = runtime.snapshot()
        first = runtime.chat('jelly')['proposal']
        now[0] = 1
        second = runtime.chat('lavender')['proposal']
        now[0] = core.TTL - 1
        validate = core.validate_patch

        def delayed(*args):
            result = validate(*args)
            now[0] = core.TTL
            return result

        with patch.object(core, 'validate_patch', side_effect=delayed):
            with self.assertRaisesRegex(core.Rejected, 'proposal-unavailable'):
                runtime.accept(first['id'], 0)
        self.assertEqual(runtime.snapshot(), before)
        with self.assertRaisesRegex(core.Rejected, 'proposal-unavailable'):
            runtime.accept(first['id'], 0)
        applied = runtime.accept(second['id'], 0)
        self.assertEqual(applied['theme']['material'], 'pearl')
        self.assertEqual(applied['revision'], 1)
        self.assertEqual(runtime.undo(1)['theme'], before['theme'])

    def test_approval_just_before_deadline_still_applies(self):
        now = [0]
        runtime = core.Runtime(clock=lambda: now[0])
        proposal = runtime.chat('jelly')['proposal']
        now[0] = core.TTL - 0.001
        self.assertEqual(runtime.accept(proposal['id'], 0)['theme']['material'], 'jelly')


if __name__ == "__main__":
    unittest.main()
