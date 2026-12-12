"""Local PDF page operations. PDFium calls are serialized across threads."""
from dataclasses import dataclass
from collections import Counter, OrderedDict
from sys import getsizeof
from io import BytesIO
from contextlib import ExitStack, closing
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
                image = bitmap.to_pil()
                # BGR conversion already owns its pixels. Other formats may
                # alias PDFium memory, so detach them before closing handles.
                if bitmap.mode != 'BGR':
                    with closing(image):
                        image = image.copy()
    # PNG compression uses only Pillow-owned pixels, not PDFium.
    with closing(image):
        out = BytesIO()
        image.save(out, format='PNG')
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

    def put(self, key, value):
        cost = getsizeof(value)
        if cost > self._max_bytes:
            return
        if key in self._items:
            self._bytes -= getsizeof(self._items.pop(key))
        while self._items and (len(self._items) >= MAX_PAGES or self._bytes + cost > self._max_bytes):
            _, old = self._items.popitem(last=False)
            self._bytes -= getsizeof(old)
        self._items[key] = value
        self._bytes += cost


class SearchCache:
    """Window-local normalized text; never retain live PDFium handles."""
    def __init__(self, max_bytes=MAX_SEARCH_CACHE_BYTES):
        self.max_bytes = max_bytes
        self.clear()

    def clear(self):
        self.documents = None
        self.texts = {}
        self.bytes = 0

    def prepare(self, documents):
        if self.documents is documents:
            return
        # Same immutable document at the same source index: preserve text.
        # Do not compare PDF bytes or retain retired documents.
        unchanged = {i for i, (old, new) in enumerate(zip(self.documents or (), documents))
                     if old is new}
        for key in tuple(self.texts):
            if key[0] not in unchanged:
                self.bytes -= getsizeof(self.texts.pop(key)) + getsizeof(key) + 128
        self.documents = documents

    def get(self, key):
        return self.texts.get(key)

    def remember(self, key, value):
        # Admit once, without eviction during a full scan (which would thrash
        # on large documents). Include key/string storage and entry overhead.
        cost = getsizeof(value) + getsizeof(key) + 128
        if (key not in self.texts and len(self.texts) < MAX_PAGES
                and self.bytes + cost <= self.max_bytes):
            self.texts[key] = value
            self.bytes += cost

    bind = prepare
    put = remember


def search_pages(documents, pages, query, *, cache=None):
    needle = unicodedata.normalize('NFC', query.strip()).casefold()
    if not needle or len(needle) > 128:
        if cache is not None:
            cache.clear()
        return []
    # PDFium emits CRLF for visual lines; normalize whitespace in both
    # the query and extracted text without removing word boundaries.
    needle = ' '.join(needle.split())
    if cache is not None:
        cache.bind(documents)
    hits = []
    groups = {}
    # Match each immutable physical page once per query, even if the layout
    # contains rotated or duplicated copies. Keep cache access/LRU order.
    matched = {}
    for index, page in enumerate(pages):
        key = (page.source, page.number)
        haystack = cache.get(key) if cache is not None else None
        if haystack is None:
            groups.setdefault(page.source, {}).setdefault(page.number, []).append(index)
        else:
            match = matched.get(key)
            if match is None:
                match = matched[key] = needle in haystack
            if match:
                hits.append(index)
    # A warm search is pure string matching, without contending for the
    # renderer's PDFium lock. Only missing pages need a live document.
    try:
        for source_index, entries in groups.items():
            # PDFium calls are globally serialized, not the detached Python
            # strings. Keep one document per source, but release the lock
            # between pages so another window can render or load a file.
            with _LOCK:
                doc = pdfium.PdfDocument(documents[source_index].data)
            try:
                for number, indices in entries.items():
                    key = (source_index, number)
                    with _LOCK, closing(doc[number]) as source, closing(source.get_textpage()) as text:
                        if text.count_chars() > 200_000:
                            raise ValueError('text-limit')
                        raw = text.get_text_range()
                    haystack = ' '.join(unicodedata.normalize('NFC', raw).casefold().split())
                    if cache is not None:
                        cache.put(key, haystack)
                    if needle in haystack:
                        hits.extend(indices)
            finally:
                with _LOCK:
                    doc.close()
    except BaseException:
        if cache is not None:
            cache.clear()
        raise
    return sorted(hits)


class _CheckedPdfTarget:
    """Carry write failures across PDFium's ctypes callback boundary."""
    def __init__(self, target):
        self.target = target
        self.error = None

    def write(self, data):
        if self.error is not None:
            return 0
        try:
            written = self.target.write(data)
            if written != len(data):
                raise OSError('short PDF write')
            return written
        except BaseException as error:
            # A Python exception escaping a ctypes callback may be ignored.
            # Keep the first failure, and do not write any subsequent chunks.
            self.error = error
            return 0


def export_pdf_checked(documents, pages, target):
    """Finish the export only if every write to the supplied stream succeeded."""
    checked = _CheckedPdfTarget(target)
    try:
        export_pdf(documents, pages, checked)
    finally:
        if checked.error is not None:
            raise checked.error


def page_indices(spec, count):
    """1-based ordered ranges and parity selectors; reject duplicate pages."""
    if (not isinstance(spec, str) or type(count) is not int
            or not 1 <= count <= MAX_PAGES or not 1 <= len(spec) <= 1024):
        raise ValueError('invalid-range')
    result, seen = [], set()
    for part in spec.casefold().split(','):
        part = part.strip()
        if part in ('odd', '홀수'):
            indices = range(0, count, 2)
        elif part in ('even', '짝수'):
            indices = range(1, count, 2)
        else:
            match = re.fullmatch(r'([0-9]{1,3}|last|마지막)(?:\s*[-–]\s*([0-9]{1,3}|last|마지막))?', part)
            if not match:
                raise ValueError('invalid-range')
            first = count if match[1] in ('last', '마지막') else int(match[1])
            last = first if match[2] is None else count if match[2] in ('last', '마지막') else int(match[2])
            if not 1 <= first <= count or not 1 <= last <= count:
                raise ValueError('invalid-range')
            step = 1 if first <= last else -1
            indices = range(first - 1, last - 1 + step, step)
        if not indices:
            raise ValueError('invalid-range')
        for index in indices:
            if index in seen:
                raise ValueError('duplicate-page')
            seen.add(index)
            result.append(index)
    return tuple(result)


def export_pdf(documents, pages, target):
    if not pages or len(pages) > MAX_PAGES:
        raise ValueError('page-limit')
    # Only two-source interleaving is eligible. The usual grouped and
    # single-page exports retain the existing one-handle path. Three runs
    # are sufficient to prove that one of two sources will be revisited.
    reuse = False
    if len(documents) == 2 and len(pages) > 2:
        runs = groupby(pages, key=lambda page: page.source)
        reuse = all(next(runs, None) is not None for _ in range(3))
    if not reuse:
        with _LOCK, pdfium.PdfDocument.new() as output:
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
        return
    remaining = Counter(page.source for page in pages)
    with _LOCK, pdfium.PdfDocument.new() as output:
        index = 0
        sources = OrderedDict()
        try:
            for source_index, group in groupby(pages, key=lambda page: page.source):
                run = tuple(group)
                source = sources.get(source_index)
                if source is None:
                    if len(sources) == 2:
                        _, expired = sources.popitem(last=False)
                        expired.close()
                    source = pdfium.PdfDocument(documents[source_index].data)
                    sources[source_index] = source
                output.import_pages(source, [page.number for page in run])
                remaining[source_index] -= len(run)
                if not remaining[source_index]:
                    sources.pop(source_index).close()
                for page in run:
                    with closing(output[index]) as imported:
                        imported.set_rotation((imported.get_rotation() + page.turns * 90) % 360)
                    index += 1
            output.save(target)
        finally:
            with ExitStack() as cleanup:
                for source in sources.values():
                    cleanup.callback(source.close)
