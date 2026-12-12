"""Keep native PDFium calls serialized but allow rendering during text work."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from threading import Event
import unittest
from unittest.mock import patch

from apps.native import pdf_core as core


def text_pdf(lines):
    kids = ' '.join(f'{4+2*i} 0 R' for i in range(len(lines)))
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
               f'<< /Type /Pages /Kids [{kids}] /Count {len(lines)} >>'.encode(),
               b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    for i, line in enumerate(lines):
        page = 4+2*i
        stream = b'BT /F1 12 Tf 10 30 Td (' + line.encode('ascii') + b') Tj ET'
        objects += [
            f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 500 500] /Resources << /Font << /F1 3 0 R >> >> /Contents {page+1} 0 R >>'.encode(),
            b'<< /Length '+str(len(stream)).encode()+b' >>\nstream\n'+stream+b'\nendstream']
    data = bytearray(b'%PDF-1.4\n')
    offsets = []
    for i, obj in enumerate(objects,1):
        offsets.append(len(data))
        data.extend(str(i).encode()+b' 0 obj\n'+obj+b'\nendobj\n')
    xref = len(data)
    data.extend(f'xref\n0 {len(objects)+1}\n0000000000 65535 f \n'.encode())
    for offset in offsets:
        data.extend(f'{offset:010d} 00000 n \n'.encode())
    data.extend(f'trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    return bytes(data)


class SearchLockTests(unittest.TestCase):
    def setUp(self):
        self.data = text_pdf(['Mallow first', 'Other', 'Mallow third'])
        self.docs, self.pages = core.append_document((), (), core.load_document('fixture.pdf', self.data))
        self.cache = core.SearchCache()

    def test_render_can_complete_during_cold_text_normalization(self):
        entered, resume = Event(), Event()
        normalize = core.unicodedata.normalize

        def paused(form, value):
            if value.startswith('Mallow first'):
                entered.set()
                if not resume.wait(10):
                    raise AssertionError('normalization gate timeout')
            return normalize(form, value)

        with patch.object(core.unicodedata, 'normalize', side_effect=paused):
            with ThreadPoolExecutor(max_workers=2) as pool:
                search = pool.submit(core.search_pages, self.docs, self.pages, 'mallow', cache=self.cache)
                try:
                    self.assertTrue(entered.wait(3))
                    render = pool.submit(core.render_page, self.docs, self.pages[1], 160)
                    try:
                        self.assertTrue(render.result(timeout=2).startswith(b'\x89PNG'))
                    except TimeoutError:
                        self.fail('render blocked by Python-only normalization')
                finally:
                    resume.set()
                self.assertEqual(search.result(timeout=5), [0, 2])
        self.assertEqual(core.search_pages(self.docs, self.pages, 'other', cache=self.cache), [1])

    def test_native_text_and_document_calls_still_require_lock(self):
        calls = []
        from contextlib import ExitStack
        checks = ((core.pdfium.PdfDocument, '__init__'), (core.pdfium.PdfDocument, 'close'),
                  (core.pdfium.PdfDocument, '__getitem__'), (core.pdfium.PdfPage, 'get_textpage'),
                  (core.pdfium.PdfTextPage, 'count_chars'), (core.pdfium.PdfTextPage, 'get_text_range'),
                  (core.pdfium.PdfTextPage, 'close'), (core.pdfium.PdfPage, 'close'))
        with ExitStack() as stack:
            for cls, name in checks:
                original = getattr(cls, name)
                def checked(*args, _original=original, _name=name, **kwargs):
                    self.assertTrue(core._LOCK._is_owned(), _name)
                    calls.append(_name)
                    return _original(*args, **kwargs)
                stack.enter_context(patch.object(cls, name, checked))
            self.assertEqual(core.search_pages(self.docs, self.pages, 'mallow', cache=self.cache), [0, 2])
        self.assertEqual(calls.count('__init__'), 1)
        self.assertEqual(calls.count('get_textpage'), 3)
        self.assertEqual(calls.count('get_text_range'), 3)
        self.assertGreaterEqual(calls.count('close'), 7)

    def test_normalization_failure_closes_document_and_clears_partial_cache(self):
        normalize = core.unicodedata.normalize
        close = core.pdfium.PdfDocument.close
        closed = []
        def failing(form, value):
            if value.startswith('Other'):
                raise ValueError('normalization failed')
            return normalize(form, value)
        def observe(doc):
            self.assertTrue(core._LOCK._is_owned())
            closed.append(doc)
            return close(doc)
        with patch.object(core.unicodedata, 'normalize', side_effect=failing), \
                patch.object(core.pdfium.PdfDocument, 'close', observe):
            with self.assertRaisesRegex(ValueError, 'normalization failed'):
                core.search_pages(self.docs, self.pages, 'mallow', cache=self.cache)
        self.assertEqual(len(closed), 1)
        self.assertIsNone(self.cache.documents)
        self.assertEqual(self.cache.texts, {})
        self.assertEqual(core.search_pages(self.docs, self.pages, 'mallow', cache=self.cache), [0, 2])
