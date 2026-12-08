import unittest
from apps.native.photo_history import EditHistory


class HistoryTests(unittest.TestCase):
    def test_undo_redo_and_branch(self):
        history = EditHistory((0, 'original', 0))
        self.assertTrue(history.push((1, 'original', 0)))
        self.assertTrue(history.push((1, 'square', 0)))
        self.assertEqual(history.undo(), (1, 'original', 0))
        self.assertTrue(history.can_redo)
        self.assertEqual(history.redo(), (1, 'square', 0))
        history.undo()
        history.push((1, 'original', 25))
        self.assertFalse(history.can_redo)
        self.assertEqual(history.undo(), (1, 'original', 0))

    def test_limit_and_noop(self):
        history = EditHistory(0, limit=2)
        self.assertFalse(history.push(0))
        for value in (1, 2, 3):
            history.push(value)
        self.assertEqual(history.undo(), 2)
        self.assertEqual(history.undo(), 1)
        self.assertFalse(history.can_undo)
        self.assertEqual(history.undo(), 1)
        history.reset(9)
        self.assertEqual(history.current, 9)
        self.assertFalse(history.can_redo)
