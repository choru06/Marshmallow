"""Keep only still-current viewport results on a directory refresh."""
import base64
import gzip
import tempfile
import unittest
from pathlib import Path

from apps.native.files import scan_directory
from apps.native.files_preview import read_preview
from apps.native.files_preview_cache import PreviewCache
from apps.native.files_thumbnail_window import ThumbnailWindow, MAX_VISIBLE
from test_files_blend_preview import fixture

SOURCE = 'data:image/png;base64,AAAA'


def key(i, revision=1):
    return (f'/work/{i}.png', (1, i, revision, 0, 0))


class ThumbnailRefreshTests(unittest.TestCase):
    def test_keep_current_and_drop_obsolete_sources(self):
        window = ThumbnailWindow()
        keys = [key(i) for i in range(MAX_VISIBLE)]
        window.set_visible(keys)
        for _ in keys:
            window.finish(window.next_job(), SOURCE)
        current = dict(keys)
        current[key(5)[0]] = key(5, 2)[1]
        del current[key(6)[0]]
        self.assertTrue(window.retain_current(current))
        self.assertEqual(len(window.visible), MAX_VISIBLE - 2)
        self.assertEqual(window.source(key(0)[0]), SOURCE)
        self.assertEqual(window.source(key(5)[0]), '')
        self.assertEqual(window.source(key(6)[0]), '')
        self.assertFalse(window.retain_current(current))
        fresh = [key(5, 2) if i == 5 else k for i, k in enumerate(keys) if i != 6]
        window.set_visible(fresh)
        job = window.next_job()
        self.assertEqual(job[1], key(5, 2))
        self.assertTrue(window.finish(job, SOURCE))
        self.assertIsNone(window.next_job())

    def test_late_work_kept_only_for_unchanged_identity(self):
        window = ThumbnailWindow()
        a, b = key(0), key(1)
        window.set_visible([a, b])
        pending = window.next_job()
        self.assertTrue(window.retain_current(dict([a])))
        self.assertTrue(window.finish(pending, SOURCE))
        window.set_visible([a, b])
        pending = window.next_job()
        self.assertEqual(pending[1], b)
        self.assertTrue(window.retain_current(dict([a])))
        # Even if a key reappears, do not accept a retired in-flight result.
        window.set_visible([a, b])
        self.assertIsNone(window.next_job())
        self.assertFalse(window.finish(pending, SOURCE))
        self.assertEqual(window.source(b[0]), '')
        fresh = window.next_job()
        self.assertNotEqual(fresh, pending)
        self.assertTrue(window.finish(fresh, SOURCE))

    def test_failed_source_does_not_retry_on_unrelated_refresh(self):
        window = ThumbnailWindow()
        a, b = key(0), key(1)
        window.set_visible([a, b])
        window.finish(window.next_job(), None)
        window.finish(window.next_job(), SOURCE)
        window.retain_current(dict([a]))
        window.set_visible([a])
        self.assertIsNone(window.next_job())
        fresh = key(0, 2)
        window.retain_current(dict([fresh]))
        window.set_visible([fresh])
        self.assertEqual(window.next_job()[1], fresh)

    def test_real_blend_replacement_keeps_other_thumbnail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stable, changed = root / 'stable.blend', root / 'changed.blend'
            original = gzip.compress(fixture(), mtime=0)
            stable.write_bytes(original)
            changed.write_bytes(original)
            cache, window = PreviewCache(), ThumbnailWindow()
            calls = []

            def decode(path, expected):
                calls.append(path)
                result = read_preview(path, expected)
                return {'kind': 'image', 'source': 'data:image/png;base64,'
                        + base64.b64encode(result['data']).decode('ascii')}

            def drain():
                while (job := window.next_job()) is not None:
                    result = cache.load(*job[1], decode)
                    self.assertTrue(window.finish(job, result['source']))

            before = scan_directory(tmp)['identities']
            window.set_visible(before.items())
            drain()
            previous = window.source(str(changed))
            unchanged = window.source(str(stable))
            replacement = root / 'replacement.blend'
            replacement.write_bytes(gzip.compress(fixture(pixels=b'\x00\xff\x00\xff\xff\xff\x00\xff'), mtime=0))
            replacement.replace(changed)
            after = scan_directory(tmp)['identities']
            self.assertTrue(window.retain_current(after))
            self.assertEqual(window.source(str(stable)), unchanged)
            self.assertEqual(window.source(str(changed)), '')
            window.set_visible(after.items())
            drain()
            self.assertNotEqual(window.source(str(changed)), previous)
            self.assertEqual(window.source(str(stable)), unchanged)
            self.assertEqual(calls.count(str(stable)), 1)
            self.assertEqual(calls.count(str(changed)), 2)
