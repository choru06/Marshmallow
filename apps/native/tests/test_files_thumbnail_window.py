import unittest

from apps.native.files_thumbnail_window import MAX_VISIBLE, MAX_SOURCE, ThumbnailWindow


SOURCE = 'data:image/png;base64,AAAA'


def key(index, revision=1):
    return (f'/work/{index}.png', (1, index, revision, 0, 0))


class ThumbnailWindowTests(unittest.TestCase):
    def test_bounded_and_single_pending(self):
        window = ThumbnailWindow()
        self.assertTrue(window.set_visible(key(i) for i in range(5000)))
        self.assertEqual(len(window.visible), MAX_VISIBLE)
        job = window.next_job()
        self.assertEqual(job[1], key(0))
        self.assertIsNone(window.next_job())
        self.assertTrue(window.finish(job, SOURCE))
        self.assertEqual(window.source(key(0)[0]), SOURCE)
        self.assertEqual(window.next_job()[1], key(1))

    def test_scroll_drops_obsolete_work_and_keeps_overlap(self):
        window = ThumbnailWindow()
        window.set_visible([key(0), key(1), key(2)])
        window.finish(window.next_job(), SOURCE)
        old = window.next_job()
        window.set_visible([key(0), key(2), key(3)])
        self.assertEqual(window.source(key(0)[0]), SOURCE)
        self.assertIsNone(window.next_job())
        self.assertFalse(window.finish(old, SOURCE))
        self.assertEqual(window.next_job()[1], key(2))
        self.assertEqual(window.source(key(1)[0]), '')

    def test_reset_rejects_late_result_even_same_path(self):
        window = ThumbnailWindow()
        window.set_visible([key(0)])
        old = window.next_job()
        window.reset()
        window.set_visible([key(0)])
        self.assertIsNone(window.next_job())
        self.assertFalse(window.finish(old, SOURCE))
        new = window.next_job()
        self.assertNotEqual(old, new)
        self.assertFalse(window.finish(old, SOURCE))
        self.assertTrue(window.finish(new, SOURCE))

    def test_changed_identity_does_not_reuse_source(self):
        window = ThumbnailWindow()
        window.set_visible([key(0)])
        window.finish(window.next_job(), SOURCE)
        window.set_visible([key(0, 2)])
        self.assertEqual(window.source(key(0)[0]), '')
        self.assertEqual(window.next_job()[1], key(0, 2))

    def test_failed_and_oversized_sources_no_retry(self):
        window = ThumbnailWindow()
        window.set_visible([key(0), key(1), key(2)])
        for source in (None, 'file:///secret', SOURCE + 'A' * MAX_SOURCE):
            self.assertTrue(window.finish(window.next_job(), source))
        self.assertIsNone(window.next_job())
        self.assertFalse(window.set_visible([key(0), key(1), key(2)]))
        self.assertEqual(window.source(key(0)[0]), '')
        self.assertEqual(window.source(key(1)[0]), '')
        self.assertEqual(window.source(key(2)[0]), '')

    def test_pause_clears_display_and_queue(self):
        window = ThumbnailWindow()
        window.set_visible([key(0), key(1)])
        window.finish(window.next_job(), SOURCE)
        job = window.next_job()
        window.reset()
        self.assertEqual(window.source(key(0)[0]), '')
        self.assertFalse(window.finish(job, SOURCE))
        self.assertIsNone(window.next_job())
