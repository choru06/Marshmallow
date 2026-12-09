"""Bounded window-local PDF raster cache, independent of page arrangement."""
from collections import OrderedDict
from threading import Lock
from .pdf_core import render_page

MAX_CACHE_BYTES = 16 * 1024 * 1024
MAX_CACHE_ENTRIES = 224


class PageRenderCache:
    def __init__(self, max_bytes=MAX_CACHE_BYTES, max_entries=MAX_CACHE_ENTRIES):
        self._lock = Lock()
        self._max_bytes = max(0, max_bytes)
        self._max_entries = max(0, max_entries)
        self._documents = ()
        self._pages = ()
        self._revision = 0
        self._items = OrderedDict()
        self._bytes = 0

    def publish(self, documents, pages, revision):
        with self._lock:
            if documents is not self._documents:
                # Append/undo can preserve immutable documents at the same
                # source index. Retire only entries whose source changed.
                unchanged = {i for i, (old, new) in enumerate(zip(self._documents, documents))
                             if old is new}
                for key in tuple(self._items):
                    if key[0] not in unchanged:
                        self._bytes -= len(self._items.pop(key))
            self._documents, self._pages, self._revision = documents, pages, revision

    def render(self, revision, index, longest):
        with self._lock:
            if revision != self._revision:
                raise ValueError('stale-image')
            if not 0 <= index < len(self._pages):
                raise ValueError('invalid-page')
            docs, page = self._documents, self._pages[index]
            key = (page.source, page.number, page.turns, longest)
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key]
        # Do not block publication or cache hits on PDFium's render lock.
        data = render_page(docs, page, longest)
        with self._lock:
            if revision != self._revision or docs is not self._documents:
                raise ValueError('stale-image')
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key]
            if self._max_entries and len(data) <= self._max_bytes:
                while self._items and (len(self._items) >= self._max_entries
                                       or self._bytes + len(data) > self._max_bytes):
                    _, old = self._items.popitem(last=False)
                    self._bytes -= len(old)
                self._items[key] = data
                self._bytes += len(data)
        return data
