import unittest

from apps.native.files_thumbnail_window import ThumbnailWindow, MAX_VISIBLE

SOURCE = 'data:image/png;base64,AAAA'


class LookupTests(unittest.TestCase):
    def test_source_lookup_never_scans_visible_entries(self):
        class NoIteration(dict):
            def items(self):
                raise AssertionError('source lookup traversed viewport')
        window = ThumbnailWindow()
        keys = [(f'/work/{i}.png', (i,)) for i in range(MAX_VISIBLE)]
        window.set_visible(keys)
        for _ in keys:
            window.finish(window.next_job(), SOURCE)
        window.visible = NoIteration(window.visible)
        self.assertEqual(window.source(keys[-1][0]), SOURCE)
        self.assertEqual(window.source('/outside.png'), '')

    def test_lookup_preserves_first_key_and_refresh_lifecycle(self):
        window = ThumbnailWindow()
        old, new = ('/a', (1,)), ('/a', (2,))
        window.set_visible([old, new])
        window.finish(window.next_job(), SOURCE)
        pending = window.next_job()
        self.assertEqual(window.source('/a'), SOURCE)
        window.retain_current({'/a': (2,)})
        self.assertEqual(window.source('/a'), '')
        self.assertTrue(window.finish(pending, SOURCE + 'B'))
        self.assertEqual(window.source('/a'), SOURCE + 'B')
        window.set_visible([old, new])
        self.assertEqual(window.source('/a'), '')
        window.set_visible([new, old])
        self.assertEqual(window.source('/a'), SOURCE + 'B')
        window.reset()
        self.assertEqual(window.source('/a'), '')
