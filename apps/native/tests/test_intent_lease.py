"""Suspend-aware calculator approval leases and expiry during preparation."""
import unittest
from unittest.mock import patch

from apps.native import intents
from apps.native.intents import CalculatorSession, Rejected


class LeaseTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.clock = patch.object(intents.time, 'clock_gettime', side_effect=lambda _: self.now)
        self.clock_mock = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.calc = CalculatorSession()

    def prepare(self, session):
        return self.calc.prepare(session, self.calc.revision, 'calculator.preview', {'expression': '2+3'})

    def test_suspend_expires_approval_without_expiring_session(self):
        session = self.calc.open()['sessionId']
        self.prepare(session)
        proposal = self.calc.pending()
        self.now += 120
        with self.assertRaisesRegex(Rejected, 'proposal-unavailable'):
            self.calc.accept(proposal['id'], proposal['baseRevision'])
        self.assertTrue(self.calc.active)
        self.assertEqual(self.calc.state()['answer'], '')
        self.assertEqual(self.calc.calculation_history(), [])
        self.assertEqual(self.prepare(session)['status'], 'approval-required')
        self.clock_mock.assert_called_with(intents.time.CLOCK_BOOTTIME)

    def test_suspend_expires_session_and_prevents_replay(self):
        session = self.calc.open()['sessionId']
        self.prepare(session)
        self.now += 300
        with self.assertRaisesRegex(Rejected, 'session-closed'):
            self.calc.observe(session)
        self.assertIsNone(self.calc.pending())
        self.assertEqual(self.calc._history, {})
        new = self.calc.open()['sessionId']
        self.assertNotEqual(session, new)
        with self.assertRaisesRegex(Rejected, 'wrong-session'):
            self.prepare(session)

    def test_expiry_during_calculation_does_not_create_approval(self):
        # Inject the clock as well: this race is independent of its implementation.
        self.calc = CalculatorSession(lambda: self.now)
        session = self.calc.open()['sessionId']
        self.now += 299
        def evaluate(expression):
            self.now += 1
            return {'ok': True, 'text': '5', 'error': ''}
        with patch.object(intents, 'calculate', side_effect=evaluate), self.assertRaisesRegex(Rejected, 'session-closed'):
            self.prepare(session)
        self.assertIsNone(self.calc._proposal)
        self.assertFalse(self.calc.active)

    def test_approval_is_capped_by_session_deadline(self):
        session = self.calc.open()['sessionId']
        self.now += 299
        self.prepare(session)
        self.assertIsNotNone(self.calc.pending())
        self.now += 1
        self.assertIsNone(self.calc.pending())
        self.assertFalse(self.calc.active)

    def test_clock_failure_revokes_access_and_local_calculation_still_works(self):
        session = self.calc.open()['sessionId']
        self.prepare(session)
        self.clock_mock.side_effect = OSError('clock unavailable')
        self.assertFalse(self.calc.active)
        self.assertIsNone(self.calc.pending())
        with self.assertRaisesRegex(Rejected, 'session-closed'):
            self.calc.open()
        self.clock_mock.side_effect = lambda _: self.now
        self.assertFalse(self.calc.active)
        self.calc.edit('4*5')
        self.assertEqual(self.calc.evaluate()['text'], '20')
        self.assertNotEqual(self.calc.open()['sessionId'], session)

    def test_transient_clock_failure_during_open_is_not_an_infinite_lease(self):
        self.clock_mock.side_effect = [OSError('clock unavailable'), self.now]
        with self.assertRaisesRegex(Rejected, 'session-closed'):
            self.calc.open()
        self.assertIsNone(self.calc._session)
