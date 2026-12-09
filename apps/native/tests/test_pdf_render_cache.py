import io
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import unittest
from unittest.mock import patch
from pypdfium2 import PdfDocument
from apps.native.pdf_core import load_document, append_document, render_page, Page
from apps.native.pdf_render_cache import PageRenderCache


def fixture(*sizes):
    out = io.BytesIO()
    with PdfDocument.new() as doc:
        for w, h in sizes:
            with closing(doc.new_page(w, h)):
                pass
        doc.save(out)
    return out.getvalue()


class PageRenderCacheTests(unittest.TestCase):
    def setUp(self):
        self.docs, self.pages = append_document((), (), load_document('a.pdf', fixture((100, 200), (200, 300))))
        self.cache = PageRenderCache()
        self.cache.publish(self.docs, self.pages, 1)

    def test_reorder_rotation_resolution_and_replacement(self):
        with patch('apps.native.pdf_render_cache.render_page', wraps=render_page) as draw:
            thumb = self.cache.render(1, 0, 160)
            full = self.cache.render(1, 0, 1600)
            self.assertEqual(thumb, render_page(self.docs, self.pages[0], 160))
            self.assertEqual(full, render_page(self.docs, self.pages[0], 1600))
            self.cache.publish(self.docs, self.pages[::-1], 2)
            self.assertEqual(self.cache.render(2, 1, 160), thumb)
            self.assertEqual(self.cache.render(2, 1, 1600), full)
            self.assertEqual(draw.call_count, 2)
            rotated = Page(0, 0, 1)
            self.cache.publish(self.docs, (rotated,), 3)
            self.assertEqual(self.cache.render(3, 0, 160), render_page(self.docs, rotated, 160))
            self.cache.publish(self.docs, self.pages, 4)
            self.assertEqual(self.cache.render(4, 0, 160), thumb)
            self.assertEqual(draw.call_count, 3)
            replacement, pages = append_document((), (), load_document('a.pdf', fixture((500, 100))))
            self.cache.publish(replacement, pages, 5)
            self.assertEqual(self.cache.render(5, 0, 160), render_page(replacement, pages[0], 160))
            self.assertEqual(draw.call_count, 4)
            self.assertNotEqual(self.cache.render(5, 0, 160), thumb)
            for revision, index in [(4, 0), (5, -1), (5, 1)]:
                with self.assertRaises(ValueError):
                    self.cache.render(revision, index, 160)

    def test_byte_and_entry_limits(self):
        with patch('apps.native.pdf_render_cache.render_page', return_value=b'1234') as draw:
            cache = PageRenderCache(max_bytes=8, max_entries=2)
            cache.publish(self.docs, self.pages, 1)
            cache.render(1, 0, 160)
            cache.render(1, 1, 160)
            cache.render(1, 0, 160)
            cache.render(1, 0, 1600)
            self.assertEqual(cache._bytes, 8)
            self.assertEqual(draw.call_count, 3)
            cache.render(1, 1, 160)
            self.assertEqual(draw.call_count, 4)
            draw.return_value = b'x'*9
            cache.render(1, 1, 1600)
            cache.render(1, 1, 1600)
            self.assertEqual(draw.call_count, 6)
            self.assertEqual(cache._bytes, 8)
            cache.publish((), (), 2)
            self.assertEqual(cache._bytes, 0)
            self.assertFalse(cache._items)

    def test_retired_render_cannot_repopulate_cache(self):
        started, resume = Event(), Event()

        def delayed(*args):
            started.set()
            if not resume.wait(5):
                raise AssertionError('test timeout')
            return render_page(*args)

        with patch('apps.native.pdf_render_cache.render_page', side_effect=delayed):
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(self.cache.render, 1, 0, 160)
                try:
                    self.assertTrue(started.wait(5))
                    self.cache.publish(self.docs, self.pages[::-1], 2)
                finally:
                    resume.set()
                with self.assertRaisesRegex(ValueError, 'stale-image'):
                    future.result(timeout=5)
        self.assertFalse(self.cache._items)
        self.assertEqual(self.cache.render(2, 0, 160), render_page(self.docs, self.pages[1], 160))

    def test_append_undo_and_replacement_keep_only_identical_sources(self):
        docs, pages = append_document((), (), load_document('a.pdf', fixture((100, 200), (200, 300))))
        cache = PageRenderCache()
        cache.publish(docs, pages, 1)
        with patch('apps.native.pdf_render_cache.render_page', wraps=render_page) as draw:
            first = cache.render(1, 0, 160)
            full = cache.render(1, 0, 1600)
            appended, extra = append_document(docs, pages, load_document('b.pdf', fixture((400, 100))))
            cache.publish(appended, extra, 2)
            self.assertEqual(cache.render(2, 0, 160), first)
            self.assertEqual(cache.render(2, 0, 1600), full)
            self.assertEqual(draw.call_count, 2)
            cache.render(2, 2, 160)
            cache.publish(docs, pages, 3)
            self.assertEqual(cache._bytes, len(first) + len(full))
            self.assertEqual(cache.render(3, 0, 160), first)
            self.assertEqual(draw.call_count, 3)
            cache.publish(appended, extra, 4)
            cache.render(4, 2, 160)
            self.assertEqual(draw.call_count, 4)
            replacement = (load_document('a.pdf', fixture((500, 100), (200, 300))), appended[1])
            cache.publish(replacement, extra, 5)
            self.assertNotEqual(cache.render(5, 0, 160), first)
            cache.render(5, 2, 160)
            self.assertEqual(draw.call_count, 5)
            cache.publish((), (), 6)
            self.assertEqual(cache._bytes, 0)
            self.assertFalse(cache._items)
            with self.assertRaisesRegex(ValueError, 'stale-image'):
                cache.render(5, 0, 160)
