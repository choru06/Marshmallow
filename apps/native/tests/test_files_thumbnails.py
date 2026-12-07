import unittest

from apps.native.files_thumbnails import ThumbnailViewport, MAX_VISIBLE, MAX_SOURCE


def key(n):
    return (f'/folder/{n}.png', (1, n, 10, 20, 30))


class ThumbnailViewportTests(unittest.TestCase):
    def setUp(self):
        self.view = ThumbnailViewport()
        self.a, self.b, self.c = [key(n) for n in range(3)]

    def test_one_job_and_visible_order(self):
        self.view.set_visible([self.a, self.b])
        first = self.view.take()
        self.assertEqual(first[1], self.a)
        self.assertIsNone(self.view.take())
        self.assertTrue(self.view.complete(first, 'data:image/png;base64,AAAA'))
        self.assertEqual(self.view.source(self.a[0]), 'data:image/png;base64,AAAA')
        self.assertEqual(self.view.take()[1], self.b)

    def test_scroll_replaces_pending_not_queue(self):
        self.view.set_visible([self.a, self.b])
        first = self.view.take()
        self.view.set_visible([self.c])
        self.assertIsNone(self.view.take())
        self.assertFalse(self.view.complete(first, 'data:image/png;base64,AAAA'))
        self.assertEqual(self.view.source(self.a[0]), '')
        self.assertEqual(self.view.take()[1], self.c)

    def test_invalidation_rejects_same_path_old_generation(self):
        self.view.set_visible([self.a])
        job = self.view.take()
        self.view.reset()
        self.view.set_visible([self.a])
        self.assertFalse(self.view.complete(job, 'data:image/png;base64,AAAA'))
        self.assertNotEqual(self.view.take(), job)
        self.assertEqual(self.view.source(self.a[0]), '')

    def test_failure_is_not_retried_until_view_changes(self):
        self.view.set_visible([self.a, self.b])
        self.assertTrue(self.view.complete(self.view.take(), ''))
        self.assertTrue(self.view.complete(self.view.take(), ''))
        self.assertIsNone(self.view.take())
        self.view.set_visible([self.a, self.b])
        self.assertIsNone(self.view.take())
        self.view.set_visible([self.b])
        self.view.set_visible([self.a, self.b])
        self.assertEqual(self.view.take()[1], self.a)

    def test_overlap_preserved_and_identity_changed(self):
        self.view.set_visible([self.a, self.b])
        self.view.complete(self.view.take(), 'data:image/png;base64,AAAA')
        self.view.set_visible([self.a, self.c])
        self.assertTrue(self.view.source(self.a[0]))
        updated = (self.a[0], (1, 0, 11, 20, 31))
        self.view.set_visible([updated, self.c])
        self.assertEqual(self.view.source(self.a[0]), '')
        self.assertEqual(self.view.take()[1], updated)

    def test_pause_blocks_next_job_and_resume_refreshes_results(self):
        self.view.set_visible([self.a, self.b])
        job = self.view.take()
        self.view.pause()
        self.assertTrue(self.view.complete(job, 'data:image/png;base64,AAAA'))
        self.assertIsNone(self.view.take())
        self.assertTrue(self.view.set_visible([self.a, self.b]))
        self.assertEqual(self.view.source(self.a[0]), 'data:image/png;base64,AAAA')
        self.assertEqual(self.view.take()[1], self.b)

    def test_limits_and_untrusted_source(self):
        self.view.set_visible(key(n) for n in range(10000))
        count = 0
        while (job := self.view.take()) is not None:
            self.view.complete(job, 'data:image/png;base64,' + 'a' * MAX_SOURCE)
            self.assertEqual(self.view.source(job[1][0]), '')
            count += 1
        self.assertEqual(count, MAX_VISIBLE)
        self.view.reset()
        self.view.set_visible([self.a])
        self.view.complete(self.view.take(), 'file:///tmp/private')
        self.assertEqual(self.view.source(self.a[0]), '')
