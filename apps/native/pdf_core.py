"""Local PDF page operations. PDFium calls are serialized across threads."""
from dataclasses import dataclass
from collections import OrderedDict
from sys import getsizeof
from io import BytesIO
from contextlib import closing
from itertools import groupby
from threading import RLock
import math
import re
import unicodedata

import pypdfium2 as pdfium

MAX_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 96 * 1024 * 1024
MAX_PAGES = 200
MAX_SEARCH_CACHE_BYTES = 8 * 1024 * 1024
MAX_DOCUMENTS = 8
_LOCK = RLock()


@dataclass(frozen=True)
class Document:
    name: str
    data: bytes
    count: int


@dataclass(frozen=True)
class Page:
    source: int
    number: int
    turns: int = 0


def load_document(name, data):
    if len(data) > MAX_BYTES or not data.startswith(b'%PDF-'):
        raise ValueError('invalid-pdf')
    with _LOCK, pdfium.PdfDocument(data) as doc:
        count = len(doc)
        if not 1 <= count <= MAX_PAGES:
            raise ValueError('page-limit')
    return Document(name, data, count)


def append_document(documents, pages, document):
    if (len(documents) >= MAX_DOCUMENTS or len(pages) + document.count > MAX_PAGES
            or sum(len(d.data) for d in documents) + len(document.data) > MAX_TOTAL_BYTES):
        raise ValueError('collection-limit')
    return (*documents, document), (*pages, *(Page(len(documents), i) for i in range(document.count)))


def render_page(documents, page, longest=1600):
    if not 32 <= longest <= 2000:
        raise ValueError('render-limit')
    with _LOCK, pdfium.PdfDocument(documents[page.source].data) as doc:
        with closing(doc[page.number]) as source:
            w, h = source.get_size()
            if not all(math.isfinite(v) and v > 0 for v in (w, h)):
                raise ValueError('invalid-page-size')
            with closing(source.render(scale=longest / max(w, h), rotation=page.turns * 90,
                                       may_draw_forms=False)) as bitmap:
                out = BytesIO()
                bitmap.to_pil().save(out, format='PNG')
                return out.getvalue()


class PdfTextCache:
    """Window-local normalized page text; no PDFium handles or disk writes."""
    def __init__(self, max_bytes=MAX_SEARCH_CACHE_BYTES):
        self._max_bytes = max(0, max_bytes)
        self.clear()

    def clear(self):
        self._documents = None
        self._items = OrderedDict()
        self._bytes = 0

    def bind(self, documents):
        if documents is not self._documents:
            self.clear()
            self._documents = documents

    def get(self, key):
        if key not in self._items:
            return None
        self._items.move_to_end(key)
        return self._items[key]

    def retain(self, keys):
        # Layout edits may remove source pages without replacing documents.
        for key in tuple(self._items):
            if key not in keys:
                self._bytes -= getsizeof(self._items.pop(key))

    def put(self, key, value, *, evict=True):
        cost = getsizeof(value)
        if cost > self._max_bytes:
            return
        if not evict and (key in self._items or len(self._items) >= MAX_PAGES
                          or self._bytes + cost > self._max_bytes):
            return
        if key in self._items:
            self._bytes -= getsizeof(self._items.pop(key))
        while self._items and (len(self._items) >= MAX_PAGES or self._bytes + cost > self._max_bytes):
            _, old = self._items.popitem(last=False)
            self._bytes -= getsizeof(old)
        self._items[key] = value
        self._bytes += cost


def search_pages(documents, pages, query, *, cache=None):
    needle = unicodedata.normalize('NFC', query.strip()).casefold()
    if not needle or len(needle) > 128:
        if cache is not None:
            cache.clear()
        return []
    if cache is not None:
        cache.bind(documents)
        cache.retain({(page.source, page.number) for page in pages})
    hits = []
    # Group by source page, not just document. Duplicate layout entries
    # share extraction even on a cold search or when too large to cache.
    groups = {}
    for index, page in enumerate(pages):
        haystack = cache.get((page.source, page.number)) if cache is not None else None
        if haystack is None:
            groups.setdefault(page.source, {}).setdefault(page.number, []).append(index)
        elif needle in haystack:
            hits.append(index)
    try:
        if groups:
            with _LOCK:
                for source_index, entries in groups.items():
                    with pdfium.PdfDocument(documents[source_index].data) as doc:
                        for number, indices in entries.items():
                            with closing(doc[number]) as source, closing(source.get_textpage()) as text:
                                if text.count_chars() > 200_000:
                                    raise ValueError('text-limit')
                                haystack = unicodedata.normalize('NFC', text.get_text_range()).casefold()
                            if cache is not None:
                                # A whole-document scan is not an interactive
                                # LRU access pattern. Keep admitted pages,
                                # avoiding eviction and re-admission churn.
                                cache.put((source_index, number), haystack, evict=False)
                            if needle in haystack:
                                hits.extend(indices)
    except BaseException:
        if cache is not None:
            cache.clear()
        raise
    return sorted(hits)

def page_indices(spec, count):
    """1-based comma/range notation; retain requested order, reject duplicates."""
    if not isinstance(spec, str) or not 1 <= count <= MAX_PAGES or not 1 <= len(spec) <= 1024:
        raise ValueError('invalid-range')
    result, seen = [], set()
    for part in spec.split(','):
        match = re.fullmatch(r'\s*([0-9]{1,3})(?:\s*[-–]\s*([0-9]{1,3}))?\s*', part)
        if not match:
            raise ValueError('invalid-range')
        first = int(match[1])
        last = int(match[2]) if match[2] is not None else first
        if not 1 <= first <= last <= count:
            raise ValueError('invalid-range')
        for index in range(first - 1, last):
            if index in seen:
                raise ValueError('duplicate-page')
            seen.add(index)
            result.append(index)
    return tuple(result)


def export_pdf(documents, pages, target):
    if not pages or len(pages) > MAX_PAGES:
        raise ValueError('page-limit')
    with _LOCK, pdfium.PdfDocument.new() as output:
        # Batch consecutive pages from the same source. No document handles
        # are retained between groups, and output order is not sorted.
        index = 0
        for source_index, group in groupby(pages, key=lambda page: page.source):
            run = tuple(group)
            with pdfium.PdfDocument(documents[source_index].data) as source:
                output.import_pages(source, [page.number for page in run])
            for page in run:
                with closing(output[index]) as imported:
                    imported.set_rotation((imported.get_rotation() + page.turns * 90) % 360)
                index += 1
        output.save(target)
