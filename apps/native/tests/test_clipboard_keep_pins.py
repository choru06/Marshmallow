import unittest
from unittest.mock import patch
from apps.native.clipboard_history import History


class KeepPinnedTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.history = History(lambda: self.now)
        self.first = self.history.add('text', b'first')
        self.history.pin(self.first, True)
        self.unpinned = self.history.add('text', b'private')
        self.second = self.history.add('image', b'\x89PNG\r\n\x1a\nfixture')
        self.history.pin(self.second, True)

    def test_keeps_pinned_identity_order_and_deadline(self):
        before = [e for e in self.history.items if e.pinned]
        self.now = 899
        self.assertEqual(self.history.clear_unpinned(), 1)
        self.assertEqual(self.history.items, before)
        self.assertIs(self.history.items[0], before[0])
        self.assertIsNone(self.history.get(self.unpinned))
        self.assertEqual(self.history.deadline, 900)
        self.assertEqual(self.history.expirations, 0)
        self.now = 900
        self.assertEqual(self.history.view(), [])
        self.assertEqual(self.history.expirations, 1)

    def test_retires_inflight_capture(self):
        generation = self.history.generation
        self.assertEqual(self.history.clear_unpinned(), 1)
        with self.assertRaisesRegex(ValueError, 'session-expired'):
            self.history.add('text', b'late', expected_generation=generation)
        self.assertEqual([e.id for e in self.history.items], [self.second, self.first])
        self.assertTrue(self.history.add('text', b'fresh'))
        self.assertEqual(self.history.deadline, 900)

    def test_expired_session_cannot_keep_pins(self):
        self.now = 900
        self.assertEqual(self.history.clear_unpinned(), 0)
        self.assertEqual(self.history.items, [])
        self.assertIsNone(self.history.deadline)
        self.assertEqual(self.history.expirations, 1)

    def test_noop_without_both_kinds(self):
        self.assertEqual(self.history.clear_unpinned(), 1)
        generation = self.history.generation
        self.assertEqual(self.history.clear_unpinned(), 0)
        self.assertEqual(self.history.generation, generation)
        self.history.pin(self.first, False)
        self.history.pin(self.second, False)
        self.assertEqual(self.history.clear_unpinned(), 0)
        self.assertEqual(len(self.history.items), 2)
        self.assertEqual(self.history.generation, generation)

    def test_clear_during_capture_planning_cannot_resurrect_removed_entry(self):
        import uuid
        allocate = uuid.uuid4
        def clear_then_allocate():
            self.history.clear_unpinned()
            return allocate()
        with patch('apps.native.clipboard_history.uuid.uuid4', side_effect=clear_then_allocate):
            with self.assertRaisesRegex(ValueError, 'session-expired'):
                self.history.add('text', b'new')
        self.assertEqual([e.id for e in self.history.items], [self.second, self.first])
