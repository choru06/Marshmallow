"""Actual PDFium regressions for bounded, window-local search text."""
import unittest
from unittest.mock import patch
from apps.native import pdf_core as core


def text_pdf(lines):
    # A small self-contained multipage PDF with a shared font. No test-only
    # PDF generator dependency, no network or files.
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


class SearchCacheTests(unittest.TestCase):
    def setUp(self):
        first = core.load_document('a.pdf',text_pdf(['Blender asset','Mallow','']))
        second = core.load_document('b.pdf',text_pdf(['Blender render','Other']))
        self.docs, self.pages = core.append_document((),(),first)
        self.docs, self.pages = core.append_document(self.docs,self.pages,second)
        self.cache = core.SearchCache()

    def search(self, query, pages=None):
        return core.search_pages(self.docs,self.pages if pages is None else pages,query,cache=self.cache)

    def test_warm_search_no_pdfium_calls_and_layout_order(self):
        self.assertEqual(self.search('blender'),[0,3])
        self.assertEqual(len(self.cache.texts),5)
        self.assertIn('',self.cache.texts.values())
        layout=(core.Page(1,0,1),core.Page(0,1),core.Page(0,0,3),core.Page(0,0),core.Page(1,1))
        with patch.object(core.pdfium,'PdfDocument',side_effect=AssertionError('warm search reopened PDF')):
            self.assertEqual(self.search('BLENDER',layout),[0,2,3])
            self.assertEqual(self.search('mallow',layout),[1])
            self.assertEqual(self.search('missing',layout),[])

    def test_new_document_tuple_and_clear(self):
        self.search('Blender')
        other=core.load_document('a.pdf',text_pdf(['Completely different']))
        docs,pages=core.append_document((),(),other)
        self.assertEqual(core.search_pages(docs,pages,'Blender',cache=self.cache),[])
        self.assertEqual(len(self.cache.texts),1)
        self.assertIs(self.cache.documents,docs)
        self.assertEqual(core.search_pages(docs,pages,'  ',cache=self.cache),[])
        self.assertIsNone(self.cache.documents)
        self.assertEqual(self.cache.bytes,0)

    def test_cold_duplicate_pages_extract_each_source_text_once(self):
        original = core.pdfium.PdfPage.get_textpage
        extracted = []
        def extract(page):
            extracted.append(page)
            return original(page)
        layout = (core.Page(0, 0), core.Page(0, 0, 3),
                  core.Page(1, 0), core.Page(1, 0, 1))
        with patch.object(core.pdfium.PdfPage, 'get_textpage', extract):
            self.assertEqual(self.search('Blender', layout), [0, 1, 2, 3])
        self.assertEqual(len(extracted), 2)

    def test_warm_duplicate_pages_match_each_physical_page_once(self):
        class CountedText(str):
            calls = 0

            def __contains__(self, needle):
                self.calls += 1
                return super().__contains__(needle)

        layout = tuple(core.Page(0, i % 3, i % 4) for i in range(core.MAX_PAGES))
        for cache in (core.SearchCache(), core.PdfTextCache()):
            core.search_pages(self.docs, self.pages[:3], 'Blender', cache=cache)
            texts = {(0, i): CountedText(cache.get((0, i))) for i in range(3)}
            cache.clear()
            cache.bind(self.docs)
            for key, value in texts.items():
                cache.put(key, value)
            for query in ('BLENDER', 'Mallow', 'missing', 'asset'):
                for value in texts.values():
                    value.calls = 0
                expected = [i for i, page in enumerate(layout)
                            if query.casefold() in str(texts[(page.source, page.number)])]
                with patch.object(core.pdfium, 'PdfDocument',
                                  side_effect=AssertionError('warm search reopened PDF')):
                    self.assertEqual(core.search_pages(self.docs, layout, query, cache=cache),
                                     expected)
                self.assertEqual(sum(value.calls for value in texts.values()), 3)

    def test_warm_search_does_not_enter_pdfium_lock(self):
        class ForbiddenLock:
            def __enter__(self):
                raise AssertionError('warm search entered PDFium lock')
            def __exit__(self, *args):
                return False
        self.search('Blender')
        with patch.object(core, '_LOCK', ForbiddenLock()):
            self.assertEqual(self.search('Mallow'), [1])

    def test_budget_and_failure_do_not_change_results(self):
        self.cache=core.SearchCache(300)
        self.assertEqual(self.search('blender'),[0,3])
        self.assertLessEqual(self.cache.bytes,300)
        self.assertGreater(len(self.cache.texts),0)
        self.assertLess(len(self.cache.texts),5)
        self.assertEqual(self.search('Mallow'),[1])
        with self.assertRaises((ValueError,IndexError,core.pdfium.PdfiumError)):
            self.search('Blender',(core.Page(0,0),core.Page(0,999)))
        self.assertIsNone(self.cache.documents)
        self.assertEqual(self.cache.bytes,0)

    def test_append_undo_redo_and_partial_replacement_preserve_only_unchanged_text(self):
        from sys import getsizeof
        original = core.pdfium.PdfPage.get_textpage
        extracted = []
        def extract(page):
            extracted.append(1)
            return original(page)
        first_docs = self.docs[:1]
        first_pages = self.pages[:3]
        with patch.object(core.pdfium.PdfPage, 'get_textpage', extract):
            self.assertEqual(core.search_pages(first_docs, first_pages, 'Blender', cache=self.cache), [0])
            self.assertEqual(len(extracted), 3)
            self.assertEqual(self.search('Blender'), [0, 3])
            self.assertEqual(len(extracted), 5)
            self.assertEqual(core.search_pages(first_docs, first_pages, 'Blender', cache=self.cache), [0])
            self.assertEqual(len(extracted), 5)
            self.assertEqual(set(self.cache.texts), {(0, 0), (0, 1), (0, 2)})
            self.assertEqual(self.search('Blender'), [0, 3])
            self.assertEqual(len(extracted), 7)
            replacement = core.load_document('a.pdf', text_pdf(['Other', 'Mallow', '']))
            docs = (replacement, self.docs[1])
            self.assertEqual(core.search_pages(docs, self.pages, 'Blender', cache=self.cache), [3])
            self.assertEqual(len(extracted), 10)
            self.assertEqual(self.cache.bytes, sum(getsizeof(k) + getsizeof(v) + 128
                                                  for k, v in self.cache.texts.items()))
            self.cache.prepare(())
            self.assertEqual(self.cache.bytes, 0)
            self.assertFalse(self.cache.texts)
