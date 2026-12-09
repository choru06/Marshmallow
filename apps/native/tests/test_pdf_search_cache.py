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
        first = core.load_document('a.pdf', text_pdf(['Blender asset', 'Mallow', '']))
        second = core.load_document('b.pdf', text_pdf(['Blender render', 'Other']))
        self.docs, self.pages = core.append_document((), (), first)
        self.docs, self.pages = core.append_document(self.docs, self.pages, second)

    def test_duplicate_pages_extract_once_even_without_cache(self):
        layout = (core.Page(1,0,1), core.Page(0,1), core.Page(0,0,3),
                  core.Page(0,0), core.Page(1,0), core.Page(1,1))
        real = core.pdfium.PdfDocument
        reads = []
        class Counted:
            def __init__(self, data):
                self.doc = real(data)
            def __enter__(self):
                return self
            def __exit__(self, *args):
                self.doc.close()
            def __getitem__(self, number):
                reads.append(number)
                return self.doc[number]
        with patch.object(core.pdfium, 'PdfDocument', side_effect=Counted):
            self.assertEqual(core.search_pages(self.docs, layout, 'BLENDER'), [0,2,3,4])
        self.assertEqual(len(reads),4)

    def test_partial_cache_stays_stable_and_layout_releases_removed_pages(self):
        from sys import getsizeof
        # Fill only two short page strings, not the whole document.
        cache = core.PdfTextCache(max_bytes=getsizeof('Blender asset')+getsizeof('Mallow'))
        self.assertEqual(core.search_pages(self.docs,self.pages,'blender',cache=cache),[0,3])
        keys = set(cache._items)
        self.assertGreater(len(keys),0)
        self.assertLess(len(keys),len(self.pages))
        self.assertEqual(core.search_pages(self.docs,self.pages,'mallow',cache=cache),[1])
        self.assertEqual(set(cache._items),keys)
        self.assertLessEqual(cache._bytes,cache._max_bytes)
        visible = tuple(page for page in self.pages if (page.source,page.number) not in keys)
        self.assertTrue(visible)
        core.search_pages(self.docs,visible,'other',cache=cache)
        self.assertTrue(keys.isdisjoint(cache._items))
        self.assertGreater(len(cache._items),0)

    def test_clear_and_failure_drop_cached_content(self):
        cache = core.PdfTextCache()
        self.assertEqual(core.search_pages(self.docs,self.pages,'Blender',cache=cache),[0,3])
        self.assertEqual(core.search_pages(self.docs,self.pages,'  ',cache=cache),[])
        self.assertIsNone(cache._documents)
        self.assertEqual(cache._bytes,0)
        core.search_pages(self.docs,self.pages,'Blender',cache=cache)
        with self.assertRaises((ValueError,IndexError,core.pdfium.PdfiumError)):
            core.search_pages(self.docs,(core.Page(0,0),core.Page(0,999)),'Blender',cache=cache)
        self.assertIsNone(cache._documents)
        self.assertEqual(cache._bytes,0)
