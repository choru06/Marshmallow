"""Real PDFium phrase search across visual line breaks and repeated pages."""
from contextlib import closing
import unittest
from unittest.mock import patch

from apps.native import pdf_core as core


def layout_pdf():
    streams = [b'BT /F1 12 Tf 20 90 Td (Blender) Tj 0 -16 Td (asset) Tj ET',
               b'BT /F1 12 Tf 20 90 Td (asset Blender) Tj ET',
               b'BT /F1 12 Tf 20 90 Td (Blender asset) Tj ET']
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
               b'<< /Type /Pages /Kids [4 0 R 6 0 R 8 0 R] /Count 3 >>',
               b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    for i, stream in enumerate(streams):
        objects += [f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << /Font << /F1 3 0 R >> >> /Contents {5+2*i} 0 R >>'.encode(),
                    b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream']
    data = bytearray(b'%PDF-1.4\n')
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(str(i).encode() + b' 0 obj\n' + obj + b'\nendobj\n')
    xref = len(data)
    data.extend(f'xref\n0 {len(objects)+1}\n0000000000 65535 f \n'.encode())
    for offset in offsets:
        data.extend(f'{offset:010d} 00000 n \n'.encode())
    data.extend(f'trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    return bytes(data)


class LayoutSearchTests(unittest.TestCase):
    def setUp(self):
        self.docs, self.pages = core.append_document((), (), core.load_document('layout.pdf', layout_pdf()))

    def test_phrase_crosses_visual_line_break_and_preserves_order(self):
        with core.pdfium.PdfDocument(self.docs[0].data) as doc:
            with closing(doc[0]) as page, closing(page.get_textpage()) as text:
                self.assertIn('\n', text.get_text_range())
        for cache in (None, core.SearchCache(), core.PdfTextCache()):
            self.assertEqual(core.search_pages(self.docs, self.pages, 'blender asset', cache=cache), [0, 2])
            self.assertEqual(core.search_pages(self.docs, self.pages, 'BLENDER\t \nasset', cache=cache), [0, 2])
            self.assertEqual(core.search_pages(self.docs, self.pages, 'asset blender', cache=cache), [1])
            self.assertEqual(core.search_pages(self.docs, self.pages, 'blenderasset', cache=cache), [])

    def test_cold_duplicate_page_is_extracted_once_without_cache_admission(self):
        layout = (core.Page(0, 0), core.Page(0, 1), core.Page(0, 0, 1), core.Page(0, 0, 2))
        original = core.pdfium.PdfPage.get_textpage
        for cache in (None, core.SearchCache(0), core.PdfTextCache(0)):
            extracted = []
            def extract(page):
                extracted.append(1)
                return original(page)
            with patch.object(core.pdfium.PdfPage, 'get_textpage', extract):
                self.assertEqual(core.search_pages(self.docs, layout, 'blender', cache=cache), [0, 1, 2, 3])
            self.assertEqual(len(extracted), 2)

    def test_warm_rearranged_search_remains_lock_free(self):
        cache = core.SearchCache()
        self.assertEqual(core.search_pages(self.docs, self.pages, 'blender', cache=cache), [0, 1, 2])
        layout = (self.pages[2], self.pages[1], self.pages[0], self.pages[0])
        with patch.object(core.pdfium, 'PdfDocument', side_effect=AssertionError('warm search reopened PDF')):
            self.assertEqual(core.search_pages(self.docs, layout, 'blender asset', cache=cache), [0, 2, 3])


if __name__ == '__main__':
    unittest.main()
