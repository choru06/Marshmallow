"""Exercise expiry between validation, planning and commit."""
import hashlib
import unittest
from unittest.mock import patch

from apps.native.clipboard_history import History


class CommitTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.history = History(lambda: self.now)
        self.old = self.history.add('text', b'old private text')
        self.history.pin(self.old, True)
        self.now = 899

    def test_expiry_during_hash_rejects_new_and_duplicate_capture(self):
        for payload in (b'new private text', b'old private text'):
            with self.subTest(payload=payload):
                self.history.clear()
                self.now = 0
                self.old = self.history.add('text', b'old private text')
                self.history.pin(self.old, True)
                self.now = 899
                sha = hashlib.sha256

                def hash_then_expire(data):
                    self.now = 900
                    return sha(data)

                with patch('apps.native.clipboard_history.hashlib.sha256', side_effect=hash_then_expire):
                    with self.assertRaisesRegex(ValueError, 'session-expired'):
                        self.history.add('text', payload)
                self.assertIsNone(self.history.deadline)
                self.assertEqual(self.history.items, [])
                self.assertNotEqual(self.history.add('text', b'fresh'), self.old)
                self.assertEqual(len(self.history.items), 1)

    def test_expiry_during_id_allocation_does_not_resurrect_old_items(self):
        import uuid
        create = uuid.uuid4

        def allocate():
            self.now = 900
            return create()

        with patch('apps.native.clipboard_history.uuid.uuid4', side_effect=allocate):
            with self.assertRaisesRegex(ValueError, 'session-expired'):
                self.history.add('text', b'new')
        self.assertEqual(self.history.items, [])
        self.assertIsNone(self.history.deadline)

    def test_retired_capture_cannot_start_new_session(self):
        generation = getattr(self.history, 'generation', 0)
        self.history.clear()
        fresh = self.history.add('text', b'fresh')
        with self.assertRaisesRegex(ValueError, 'session-expired'):
            self.history.add('text', b'late', expected_generation=generation)
        self.assertEqual([entry.id for entry in self.history.items], [fresh])

    def test_valid_duplicate_keeps_id_pin_and_original_deadline(self):
        self.assertEqual(self.history.add('text', b'old private text'), self.old)
        self.assertTrue(self.history.get(self.old).pinned)
        self.assertEqual(self.history.deadline, 900)
        self.now = 900
        fresh = self.history.add('text', b'fresh')
        self.assertNotEqual(fresh, self.old)
        self.assertEqual(self.history.deadline, 1800)
