"""Concurrent PDF raster requests share only the current publication's work."""
import io
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from threading import Event
import unittest
from unittest.mock import patch

from pypdfium2 import PdfDocument
from apps.native.pdf_core import load_document, Page, render_page
from apps.native import pdf_render_cache as module


def fixture():
    out = io.BytesIO()
    with PdfDocument.new() as doc:
        with closing(doc.new_page(100, 200)):
            pass
        doc.save(out)
    return (load_document('fixture.pdf', out.getvalue()),)


class RenderCoalescingTests(unittest.TestCase):
    def setUp(self):
        self.docs = fixture()
        self.pages = (Page(0, 0), Page(0, 0), Page(0, 0, 1))
        self.cache = module.PageRenderCache(max_entries=0)
        self.cache.publish(self.docs, self.pages, 1)
        self.entered, self.joined, self.resume = Event(), Event(), Event()
        self.calls = []
        joined = self.joined

        class ObservedFuture(Future):
            def result(self, *args, **kwargs):
                joined.set()
                return super().result(*args, **kwargs)

        self.enterContext(patch.object(module, 'Future', ObservedFuture, create=True))
        self.pool = self.enterContext(ThreadPoolExecutor(max_workers=3))
        self.addCleanup(self.resume.set)

    def delayed(self, docs, page, longest):
        self.calls.append((page, longest))
        if len(self.calls) == 1:
            self.entered.set()
        else:
            self.joined.set()
        if not self.resume.wait(5):
            raise AssertionError('render gate timeout')
        return render_page(docs, page, longest)

    def pair(self):
        first = self.pool.submit(self.cache.render, 1, 0, 160)
        self.assertTrue(self.entered.wait(2))
        second = self.pool.submit(self.cache.render, 1, 1, 160)
        self.assertTrue(self.joined.wait(2))
        return first, second

    def test_duplicate_physical_page_shares_uncached_render(self):
        with patch.object(module, 'render_page', side_effect=self.delayed):
            try:
                first, second = self.pair()
            finally:
                self.resume.set()
            self.assertEqual(first.result(timeout=5), second.result(timeout=5))
        self.assertEqual(self.calls, [(Page(0, 0), 160)])
        self.assertEqual(self.cache._bytes, 0)

    def test_retired_waiters_cannot_publish_or_join_new_revision(self):
        self.cache = module.PageRenderCache()
        self.cache.publish(self.docs, self.pages, 1)
        with patch.object(module, 'render_page', side_effect=self.delayed):
            try:
                first, second = self.pair()
                self.cache.publish(self.docs, self.pages, 2)
                new = self.pool.submit(self.cache.render, 2, 0, 160)
            finally:
                self.resume.set()
            for future in (first, second):
                with self.assertRaisesRegex(ValueError, 'stale-image'):
                    future.result(timeout=5)
            self.assertEqual(new.result(timeout=5), render_page(self.docs, self.pages[0], 160))
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(self.cache._items), 1)

    def test_failed_render_releases_waiters_and_allows_retry(self):
        error = OSError('render failed')

        def failure(*args):
            self.delayed(*args)
            raise error

        with patch.object(module, 'render_page', side_effect=failure):
            try:
                first, second = self.pair()
            finally:
                self.resume.set()
            for future in (first, second):
                with self.assertRaisesRegex(OSError, 'render failed'):
                    future.result(timeout=5)
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(self.cache.render(1, 0, 160).startswith(b'\x89PNG'))

    def test_different_rotation_and_resolution_never_share_work(self):
        with patch.object(module, 'render_page', wraps=render_page) as draw:
            outputs = [self.pool.submit(self.cache.render, 1, i, edge)
                       for i, edge in ((0, 160), (2, 160), (0, 320))]
            data = [future.result(timeout=5) for future in outputs]
        self.assertEqual(draw.call_count, 3)
        self.assertEqual(len(set(data)), 3)
