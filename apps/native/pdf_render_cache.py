"""Bounded window-local PDF raster cache, independent of page arrangement."""
from collections import OrderedDict
from concurrent.futures import Future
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
        self._pending = {}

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
            if (revision != self._revision or documents is not self._documents
                    or pages is not self._pages):
                # Do not join work from a retired publication, even if its
                # physical page key is also present in the new arrangement.
                self._pending = {}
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
            pending = self._pending
            future = pending.get(key)
            leader = future is None
            if leader:
                future = pending[key] = Future()
        # Do not hold the cache lock while rendering or joining an owner.
        if not leader:
            data = future.result()
            with self._lock:
                if pending is not self._pending:
                    raise ValueError('stale-image')
            return data
        try:
            data = render_page(docs, page, longest)
            with self._lock:
                if pending is not self._pending:
                    raise ValueError('stale-image')
                if self._max_entries and len(data) <= self._max_bytes:
                    while self._items and (len(self._items) >= self._max_entries
                                           or self._bytes + len(data) > self._max_bytes):
                        _, old = self._items.popitem(last=False)
                        self._bytes -= len(old)
                    self._items[key] = data
                    self._bytes += len(data)
        except BaseException as error:
            future.set_exception(error)
            raise
        else:
            future.set_result(data)
            return data
        finally:
            with self._lock:
                pending.pop(key, None)
