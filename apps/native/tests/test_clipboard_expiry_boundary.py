import hashlib
import unittest
from unittest.mock import patch
from apps.native.clipboard_history import Entry, History


class ExpiryBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.now = [0]
        self.history = History(lambda: self.now[0])
        self.old = self.history.add('text', b'private')
        self.history.pin(self.old, True)
        self.now[0] = 899

    def test_new_and_duplicate_capture_cannot_resurrect_retired_entries(self):
        for data in (b'new', b'private'):
            with self.subTest(data=data):
                self.setUp()
                original = hashlib.sha256
                def expired(value):
                    self.now[0] = 900
                    return original(value)
                with patch('apps.native.clipboard_history.hashlib.sha256', side_effect=expired):
                    with self.assertRaisesRegex(ValueError, 'session-expired'):
                        self.history.add('text', data)
                self.assertEqual(self.history.items, [])
                self.assertIsNone(self.history.deadline)
                fresh = self.history.add('text', b'fresh')
                self.assertNotEqual(fresh, self.old)
                self.assertEqual(self.history.view()[0]['id'], fresh)
                self.assertEqual(self.history.deadline, 1800)

    def test_generation_guards_acquisition_even_after_explicit_clear(self):
        generation = getattr(self.history, 'generation', 0)
        self.history.clear()
        with self.assertRaisesRegex(ValueError, 'session-expired'):
            self.history.add('text', b'captured', expected_generation=generation)
        self.assertEqual(self.history.items, [])

    def test_generation_guards_acquisition_after_expiry_before_add(self):
        generation = getattr(self.history, 'generation', 0)
        self.now[0] = 900
        with self.assertRaisesRegex(ValueError, 'session-expired'):
            self.history.add('text', b'captured', expected_generation=generation)
        self.assertEqual(self.history.items, [])

    def test_view_crossing_deadline_discards_materialized_content(self):
        original = Entry.summary
        def summary(entry):
            self.now[0] = 900
            return original(entry)
        with patch.object(Entry, 'summary', summary):
            self.assertEqual(self.history.view(), [])
        self.assertEqual(self.history.items, [])
        self.assertIsNone(self.history.deadline)

    def test_normal_capture_preserves_session_and_expiry_reports_once(self):
        generation = getattr(self.history, 'generation', 0)
        self.assertEqual(self.history.add('text', b'private', expected_generation=generation), self.old)
        self.assertEqual(self.history.deadline, 900)
        self.now[0] = 900
        self.assertTrue(self.history.expire())
        self.assertFalse(self.history.expire())
        self.assertEqual(self.history.expirations, 1)
        self.history.clear()
        self.assertEqual(self.history.expirations, 1)
