"""Byte counts remain integer, monotonic and bounded across both update APIs."""
import unittest
from threading import Event, Thread

from apps.native.files_progress import CopyProgress


class CopyProgressTests(unittest.TestCase):
    def test_update_rejects_noninteger_counts_without_mutation(self):
        progress = CopyProgress(100)
        progress.update(20)
        for value in (20.5, 40.0, True, False, '40', None, float('nan'), float('inf')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                progress.update(value)
            self.assertEqual(progress.percent, 20)
        progress.update(40)
        self.assertEqual(progress.percent, 40)
        self.assertIs(type(progress.percent), int)

    def test_report_validates_atomically_and_total_is_read_only(self):
        progress = CopyProgress()
        for done, total in ((1, None), (1, True), (1, 1.0), (-1, 100), (101, 100), (1.5, 100)):
            with self.subTest(done=done, total=total), self.assertRaises(ValueError):
                progress.report(done, total)
            self.assertIsNone(progress.total)
            self.assertEqual(progress.percent, -1)
        progress.report(20, 100)
        for done, total in ((19, 100), (50, 101), (101, 100), (50.0, 100)):
            with self.subTest(done=done, total=total), self.assertRaises(ValueError):
                progress.report(done, total)
            self.assertEqual(progress.total, 100)
            self.assertEqual(progress.percent, 20)
        with self.assertRaises(AttributeError):
            progress.total = 10
        self.assertEqual(progress.total, 100)
        progress.update(100)
        self.assertEqual(progress.percent, 99)

    def test_boundaries(self):
        for total in (-1, False, 1.0, '1'):
            with self.subTest(total=total), self.assertRaises(ValueError):
                CopyProgress(total)
        empty = CopyProgress(0)
        empty.update(0)
        self.assertEqual(empty.percent, 0)
        unknown = CopyProgress()
        with self.assertRaises(ValueError):
            unknown.update(0)
        self.assertEqual(unknown.percent, -1)
        unknown.report(0, 0)
        self.assertEqual(unknown.percent, 0)
        huge = CopyProgress(2**63)
        huge.update(2**62)
        self.assertEqual(huge.percent, 50)
        huge.update(2**63)
        self.assertEqual(huge.percent, 99)

    def test_worker_and_reader_observe_monotonic_integer_progress(self):
        progress = CopyProgress()
        ready, release, completed = Event(), Event(), Event()
        def worker():
            progress.report(20, 100)
            ready.set()
            release.wait(2)
            progress.update(100)
            completed.set()
        thread = Thread(target=worker)
        thread.start()
        try:
            self.assertTrue(ready.wait(2))
            self.assertEqual((progress.total, progress.percent), (100, 20))
            release.set()
            self.assertTrue(completed.wait(2))
            self.assertEqual((progress.total, progress.percent), (100, 99))
        finally:
            release.set()
            thread.join(2)
        self.assertFalse(thread.is_alive())


if __name__ == '__main__':
    unittest.main()
