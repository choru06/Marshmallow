"""Local PDF page operations. PDFium calls are serialized across threads."""
from dataclasses import dataclass
from io import BytesIO
from contextlib import closing
from threading import RLock
import math
import unicodedata

import pypdfium2 as pdfium

MAX_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 96 * 1024 * 1024
MAX_PAGES = 200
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


def search_pages(documents, pages, query):
    needle = unicodedata.normalize('NFC', query.strip()).casefold()
    if not needle or len(needle) > 128:
        return []
    hits = []
    with _LOCK:
        for index, page in enumerate(pages):
            with pdfium.PdfDocument(documents[page.source].data) as doc:
                with closing(doc[page.number]) as source, closing(source.get_textpage()) as text:
                    count = text.count_chars()
                    if count > 200_000:
                        raise ValueError('text-limit')
                    haystack = unicodedata.normalize('NFC', text.get_text_range()).casefold()
                    if needle in haystack:
                        hits.append(index)
    return hits


def export_pdf(documents, pages, target):
    if not pages or len(pages) > MAX_PAGES:
        raise ValueError('page-limit')
    with _LOCK, pdfium.PdfDocument.new() as output:
        for index, page in enumerate(pages):
            with pdfium.PdfDocument(documents[page.source].data) as source:
                output.import_pages(source, [page.number])
            with closing(output[index]) as imported:
                imported.set_rotation((imported.get_rotation() + page.turns * 90) % 360)
        output.save(target)
