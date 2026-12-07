import io
from contextlib import closing
import unittest
from pypdfium2 import PdfDocument
from apps.native.pdf_core import load_document, append_document, render_page, export_pdf, search_pages, Page


def fixture(*sizes):
    out = io.BytesIO()
    with PdfDocument.new() as doc:
        for w, h in sizes:
            with closing(doc.new_page(w, h)):
                pass
        doc.save(out)
    return out.getvalue()


class PdfTests(unittest.TestCase):
    def test_page_operations(self):
        a = load_document('a.pdf', fixture((100, 200), (200, 300)))
        b = load_document('b.pdf', fixture((400, 500)))
        docs, pages = append_document((), (), a)
        docs, pages = append_document(docs, pages, b)
        self.assertEqual(len(pages), 3)
        data = render_page(docs, Page(0, 0, 1), 160)
        self.assertTrue(data.startswith(b'\x89PNG'))
        from PIL import Image
        self.assertEqual(Image.open(io.BytesIO(data)).size, (160, 80))
        out = io.BytesIO()
        export_pdf(docs, (pages[2], Page(0, 0, 1)), out)
        with PdfDocument(out.getvalue()) as pdf:
            self.assertEqual(len(pdf), 2)
            with closing(pdf[0]) as first, closing(pdf[1]) as second:
                self.assertEqual(first.get_size(), (400, 500))
                self.assertEqual(second.get_rotation(), 90)
                self.assertEqual(second.get_size(), (200, 100))
        self.assertEqual(search_pages(docs, pages, 'not present'), [])

    def test_reject_invalid(self):
        with self.assertRaises(ValueError):
            load_document('x.pdf', b'not PDF')
        with self.assertRaises(ValueError):
            export_pdf((), (), io.BytesIO())
